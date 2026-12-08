import base64
import hashlib
import json
import os
import re
import sqlite3
import stat
import struct
import subprocess
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from .isolated_process import ProcessError, run_isolated
from .process_tree import ProcessTree
from .request_context import checkpoint
from .source_path import _components, _is_file, _safe_absolute


_MAX_FILES = 64
_MAX_SAFE_ID = 9_007_199_254_740_991
_MAX_ROUTES = 64
_MAX_DEPTH = 12
_MAX_FOLDER_ENTRIES = 20_000
_MAX_BATCH_ENTRIES = 100_000
_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_RESPONSE_BYTES = 7 * 1024 * 1024  # Leave room for the worker envelope.
_RESOLVER_TIMEOUT = 4.0
_THUMBNAIL_RESOLVER_TIMEOUT = 8.0
_THUMBNAIL_EDGE = 96
_MAX_THUMBNAIL_BYTES = 48 * 1024
_MAX_DECODE_PIXELS = 16 * 1024 * 1024
_EXTENSIONS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
_DECODERS = {"jpeg": "mjpeg", "png": "png", "webp": "webp"}
_QUALIFIERS = ("", "coverartwork", "coverart", "cover", "artwork", "image", "front")
_CONVENTIONAL = (("cover", "coverart", "coverartwork"), ("folder", "front", "artwork", "albumart"))
_AUDIO_LAYOUT = frozenset(("audio", "audiofiles", "aiff", "effects", "files", "flac", "mono", "mp3", "ogg",
                           "samples", "sfx", "soundeffects", "sounds", "stereo", "wav", "wave", "wavs"))
_FORMAT_FOLDER = re.compile(r"(?:(?:wav|aiff|flac))?(?:16|24|32)bit(?:441|44|48|96|192)khz|(?:441|44|48|96|192)khz")
_NUMBERED_AUDIO = re.compile(r"1\.\s+(.+)")
_DESIGNED_GROUP = re.compile(r"designed(?:[ _-]+\w.*)?", re.IGNORECASE)
_NUMBERED_ART_RANKS = (
    ("", "cover", "coverart", "coverartwork"),
    ("boxartflat", "boxflat", "flat"),
    ("boxart", "frontbox", "front"),
    ("soundminerart", "artwork"),
    ("thumbnail", "square"),
)


def _name_key(value):
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def _layout_branch(indexed, folder):
    relative = indexed.relative_to(folder).parts
    if len(relative) == 1:
        return True
    child = _name_key(relative[0])
    return child in _AUDIO_LAYOUT or _FORMAT_FOLDER.fullmatch(child) is not None


def _named_pack_branch(indexed, folder):
    relative = indexed.relative_to(folder).parts
    name = _name_key(folder.name)
    child = relative[0].casefold()
    return len(relative) > 1 and bool(name) and child.endswith("(pack)") and _name_key(child[:-6]) == name


def _numbered_pack_title(indexed, folder):
    relative = indexed.relative_to(folder).parts
    audio = _NUMBERED_AUDIO.fullmatch(relative[0]) if len(relative) > 1 else None
    if audio is None:
        return None
    titles = {_name_key(folder.name), _name_key(folder.name.partition(" - ")[2])} - {""}
    label = audio[1]
    for value in (label, re.split(r"\s+-\s+by\s+", label, maxsplit=1, flags=re.I)[0]):
        if (key := _name_key(value)) in titles:
            return key
    return None


def _design_role(name):
    if _name_key(name) == "constructionkit":
        return "construction"
    if _DESIGNED_GROUP.fullmatch(name):
        return "designed"
    return None


def _absolute_path(value):
    if not isinstance(value, str) or len(value) > 32760 or value.startswith("\\\\.\\") or any(ord(ch) < 32 for ch in value):
        return None
    path = Path(value)
    return path if _safe_absolute(path) else None


def _read_catalog(database, file_ids):
    uri = Path(database).absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=.2)) as connection:
        connection.execute("BEGIN")
        placeholders = ",".join("?" for _ in file_ids)
        rows = connection.execute(
            "SELECT a.id,a.library_id,a.path,l.root_path FROM audio_files a JOIN libraries l ON l.id=a.library_id "
            f"WHERE a.available=1 AND a.id IN ({placeholders})", file_ids,
        ).fetchall()
        aliases = {}
        for _, library_id, _, _ in rows:
            if library_id in aliases:
                continue
            mappings = connection.execute(
                "SELECT original_root,replacement_root FROM path_aliases WHERE library_id=? LIMIT ?",
                (library_id, _MAX_ROUTES + 1),
            ).fetchall()
            aliases[library_id] = () if len(mappings) > _MAX_ROUTES else tuple(
                (old, new) for original, replacement in mappings
                if (old := _absolute_path(original)) is not None and (new := _absolute_path(replacement)) is not None
            )
    return {file_id: (library_id, path, root, aliases[library_id]) for file_id, library_id, path, root in rows}


def _route(indexed, library, aliases):
    # Match playback precedence: direct path, then the longest matching alias.
    # Multiple live destinations at the same precedence do not prove an origin.
    if _is_file(indexed):
        return indexed, library, library
    candidates = defaultdict(set)
    for old, target in aliases:
        if old == indexed or not indexed.is_relative_to(old):
            continue
        source = target / indexed.relative_to(old)
        if library.is_relative_to(old):
            boundary = (library, target / library.relative_to(old))
        else:
            boundary = (old, target)
        candidates[len(old.parts)].add((source, *boundary))
    for length in sorted(candidates, reverse=True):
        live = [route for route in candidates[length] if _is_file(route[0])]
        if live:
            return live[0] if len(live) == 1 else None
    return None


def _recognizes_image(header, kind):
    if kind == "jpeg":
        return header.startswith(b"\xff\xd8\xff")
    if kind == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    return header.startswith(b"RIFF") and header[8:12] == b"WEBP"


def _thumbnail_png(payload, kind, ffmpeg):
    factor = f"min(1,{_THUMBNAIL_EDGE}/max(iw,ih))"
    scale = f"scale=w='max(1,round(iw*{factor}))':h='max(1,round(ih*{factor}))':flags=area,setsar=1"
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror",
               "-max_alloc", "67108864", "-filter_threads", "1", "-threads", "1",
               "-max_pixels", str(_MAX_DECODE_PIXELS), "-protocol_whitelist", "pipe",
               "-f", "image2pipe", "-c:v", _DECODERS[kind], "-i", "pipe:0",
               "-map", "0:v:0", "-frames:v", "1", "-vf", scale, "-threads", "1",
               "-c:v", "png", "-pix_fmt", "rgba", "-map_metadata", "-1", "-fflags", "+bitexact",
               "-flags:v", "+bitexact", "-fs", str(_MAX_THUMBNAIL_BYTES), "-f", "image2pipe", "pipe:1"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        # A cancelled Windows resolver must also terminate its active decoder.
        tree = None
        try:
            tree = ProcessTree(process)
            output, _ = process.communicate(payload, timeout=2)
        except subprocess.TimeoutExpired:
            return None
        finally:
            if tree is not None:
                tree.close()
            if process.poll() is None:
                process.kill()
        if process.returncode or not 24 <= len(output) <= _MAX_THUMBNAIL_BYTES:
            return None
    if not _recognizes_image(output, "png") or output[12:16] != b"IHDR":
        return None
    width, height = struct.unpack_from(">II", output, 16)
    return output if 1 <= min(width, height) <= max(width, height) <= _THUMBNAIL_EDGE else None


def _image_src(path, kind, ffmpeg=None):
    info = path.stat(follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= _MAX_IMAGE_BYTES
            or path.resolve(strict=True) != path):
        return None
    with path.open("rb") as file:
        payload = file.read(_MAX_IMAGE_BYTES + 1)
    if len(payload) > _MAX_IMAGE_BYTES or not _recognizes_image(payload[:12], kind):
        return None
    if ffmpeg is not None:
        payload = _thumbnail_png(payload, kind, ffmpeg)
        if payload is None:
            return None
        kind = "png"
    image = base64.b64encode(payload).decode("ascii")
    return f"data:image/{kind};base64,{image}"


def _empty_batch(file_ids):
    return {"byFile": dict.fromkeys(map(str, file_ids)), "covers": {}}


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class _Resolver:
    def __init__(self):
        self.remaining_entries = _MAX_BATCH_ENTRIES
        self.folders = {}
        self.boundaries = {}
        self.numbered_covers = {}
        self.grouped_covers = {}

    def _scan(self, folder, named_subdirs=None, *, subdir_key=_name_key):
        images = defaultdict(list)
        with os.scandir(folder) as entries:
            for count, entry in enumerate(entries):
                if count >= _MAX_FOLDER_ENTRIES or not self.remaining_entries:
                    return None
                self.remaining_entries -= 1
                path = Path(entry.name)
                kind = _EXTENSIONS.get(path.suffix.lower())
                if kind and entry.is_file(follow_symlinks=False):
                    images[_name_key(path.stem)].append((folder / path, kind))
                elif named_subdirs is not None and (key := subdir_key(path.name)) in named_subdirs:
                    child = folder / path
                    if entry.is_dir(follow_symlinks=False) and child.resolve(strict=True) == child:
                        named_subdirs[key].append(child)
        return images

    def _numbered_art(self, folder, title, full_title):
        artwork = folder / "2. Artwork"
        if not artwork.is_dir() or artwork.resolve(strict=True) != artwork:
            return None
        nested = {key: [] for name in (title, full_title) for key in (name, name + "artwork")}
        direct = self._scan(artwork, named_subdirs=nested)
        if direct is None:
            return None
        image_sets = [direct]
        # Only one level below the dedicated artwork folder, and only the matching title.
        for matches in nested.values():
            for child in matches:
                if (images := self._scan(child)) is None:
                    return None
                image_sets.append(images)
        for qualifiers in _NUMBERED_ART_RANKS:
            stems = {name + qualifier for name in (title, full_title) for qualifier in qualifiers}
            candidates = {choice for images in image_sets for stem in stems for choice in images.get(stem, ())}
            if len(candidates) > 1:
                return None
            if candidates:
                image, kind = candidates.pop()
                if 0 < image.stat(follow_symlinks=False).st_size <= _MAX_IMAGE_BYTES:
                    return image, kind
        return None

    def _grouped_art(self, folder, full_title):
        if not full_title:
            return None
        branches = {"construction": [], "designed": []}
        images = self._scan(folder, named_subdirs=branches, subdir_key=_design_role)
        if images is None or not all(branches.values()):
            return None
        # Sibling audio roles establish the bundle; only artwork named for it qualifies.
        stems = {full_title + qualifier for qualifier in _QUALIFIERS} - set().union(*_CONVENTIONAL)
        matches = [choice for stem in stems for choice in images.get(stem, ())]
        return matches[0] if len(matches) == 1 else None

    def _find(self, indexed, route):
        source, indexed_boundary, boundary = route
        if boundary not in self.boundaries:
            self.boundaries[boundary] = boundary.resolve(strict=True)
        physical_boundary = self.boundaries[boundary]
        physical_source = source.resolve(strict=True)
        if physical_source != physical_boundary / indexed.relative_to(indexed_boundary):
            return None  # Do not associate files redirected within or out of the mapped subtree.
        folder, indexed_folder = physical_source.parent, indexed.parent
        for _ in range(_MAX_DEPTH):
            layout = _layout_branch(indexed, indexed_folder)
            if indexed_folder.name and (layout or _named_pack_branch(indexed, indexed_folder)):
                if folder not in self.folders:
                    try:
                        self.folders[folder] = self._scan(folder)
                    except OSError:
                        self.folders[folder] = None
                images = self.folders[folder]
                if images is None:
                    return None  # An incomplete scan cannot disambiguate a cover.
                names = {_name_key(indexed_folder.name)}
                if layout:
                    names.add(_name_key(folder.name))
                names.discard("")
                named = {name + qualifier for name in names for qualifier in _QUALIFIERS}
                # A named (PACK) wrapper proves only artwork named for that indexed package.
                ranks = (named, *_CONVENTIONAL) if layout else (named.difference(*_CONVENTIONAL),)
                for stems in ranks:
                    matches = [candidate for stem in stems for candidate in images.get(stem, ())]
                    if matches:
                        return (indexed_folder, *matches[0]) if len(matches) == 1 else None
            if title := _numbered_pack_title(indexed, indexed_folder):
                full_title = _name_key(indexed_folder.name)
                key = folder, title, full_title
                if key not in self.numbered_covers:
                    try:
                        self.numbered_covers[key] = self._numbered_art(folder, title, full_title)
                    except (OSError, RuntimeError):
                        self.numbered_covers[key] = None
                if match := self.numbered_covers[key]:
                    return indexed_folder, *match
            relative = indexed.relative_to(indexed_folder).parts
            if len(relative) > 1 and _design_role(relative[0]):
                full_title = _name_key(indexed_folder.name)
                key = folder, full_title
                if key not in self.grouped_covers:
                    try:
                        self.grouped_covers[key] = self._grouped_art(folder, full_title)
                    except (OSError, RuntimeError):
                        self.grouped_covers[key] = None
                if match := self.grouped_covers[key]:
                    return indexed_folder, *match
            if indexed_folder == indexed_boundary:
                return None
            folder, indexed_folder = folder.parent, indexed_folder.parent
        return None

    def find(self, indexed_text, root_text, aliases):
        indexed, library = _absolute_path(indexed_text), _absolute_path(root_text)
        if indexed is None or library is None or indexed == library or not indexed.is_relative_to(library):
            return None
        route = _route(indexed, library, aliases)
        return self._find(indexed, route) if route is not None else None


def _resolve_batch(database, file_ids, ffmpeg=None):
    result = _empty_batch(file_ids)
    try:
        rows = _read_catalog(database, file_ids)
    except (OSError, sqlite3.Error, ValueError):
        return result
    resolver = _Resolver()
    packages = {}
    associations = defaultdict(list)
    for file_id in file_ids:
        if file_id not in rows:
            continue
        library_id, *record = rows[file_id]
        try:
            found = resolver.find(*record)
        except (OSError, ValueError, RuntimeError):
            continue
        if found is None:
            continue
        indexed_folder, image, kind = found
        package_id = hashlib.sha256(_encode([library_id, _components(indexed_folder)])).hexdigest()
        candidate = (library_id, indexed_folder, image, kind)
        if packages.setdefault(package_id, candidate) != candidate:
            packages[package_id] = None  # The same indexed package has conflicting physical origins.
        associations[package_id].append(str(file_id))

    remaining = _MAX_RESPONSE_BYTES - len(_encode(result))
    images = {}
    for package_id, candidate in packages.items():
        if candidate is None:
            continue
        library_id, indexed_folder, image, kind = candidate
        if image not in images:
            try:
                images[image] = _image_src(image, kind) if ffmpeg is None else _image_src(image, kind, ffmpeg)
            except (OSError, ValueError, RuntimeError):
                images[image] = None
        src = images[image]
        if src is None:
            continue
        cover = {"packageId": package_id, "packageName": indexed_folder.name,
                 "libraryId": library_id, "pathPrefix": str(indexed_folder), "src": src}
        keys = associations[package_id]
        cost = len(_encode(cover)) + len(package_id) + 4 + len(keys) * (len(package_id) - 2)
        if cost <= remaining:
            result["covers"][package_id] = cover
            result["byFile"].update(dict.fromkeys(keys, package_id))
            remaining -= cost
        else:
            images[image] = None  # Avoid retaining or rereading oversized results.
    return result


def serve_covers(arguments):
    sys.stdout.buffer.write(_encode(_resolve_batch(arguments["database"], arguments["file_ids"], arguments.get("ffmpeg"))))


def _lookup(database, file_ids, *, thumbnail=False):
    checkpoint()
    if not file_ids:
        return _empty_batch(file_ids)
    # A Windows offline-drive probe may block inside the OS; reap the helper on timeout or cancellation.
    try:
        arguments = {"database": str(database), "file_ids": file_ids}
        if thumbnail:
            from .audio import resolve_ffmpeg

            ffmpeg = resolve_ffmpeg()
            if ffmpeg is None:
                return _empty_batch(file_ids)
            arguments["ffmpeg"] = str(ffmpeg)
        payload, _ = run_isolated(__name__, "serve_covers", arguments,
                                  check_cancel=checkpoint,
                                  timeout=_THUMBNAIL_RESOLVER_TIMEOUT if thumbnail else _RESOLVER_TIMEOUT,
                                  max_output_bytes=_MAX_RESPONSE_BYTES)
        checkpoint()
        return json.loads(payload)
    except (OSError, ProcessError, ValueError):
        return _empty_batch(file_ids)


def package_covers(database, file_ids, *, thumbnail=False):
    if (type(file_ids) is not list or len(file_ids) > _MAX_FILES
            or any(type(file_id) is not int or not 1 <= file_id <= _MAX_SAFE_ID for file_id in file_ids)):
        raise ValueError(f"file_ids must be an array of at most {_MAX_FILES} positive safe integer IDs")
    if type(thumbnail) is not bool:
        raise ValueError("thumbnail must be a boolean")
    return _lookup(database, list(dict.fromkeys(file_ids)), thumbnail=thumbnail)


def package_cover(database, file_id, *, include_package=False):
    if type(file_id) is not int or not 1 <= file_id <= 2**63 - 1:
        return None
    if type(include_package) is not bool:
        raise ValueError("include_package must be a boolean")
    batch = _lookup(database, [file_id])
    cover = batch["covers"].get(batch["byFile"][str(file_id)])
    if cover is None or include_package:
        return cover
    return {"packageName": cover["packageName"], "src": cover["src"]}

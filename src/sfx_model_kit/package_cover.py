import base64
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .source_path import _safe_absolute, read_routes, resolve_source


_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_EXTENSIONS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
_QUALIFIERS = ("coverartwork", "coverart", "cover", "artwork", "image", "front")
_CONVENTIONAL_RANK = dict.fromkeys(("cover", "coverart", "coverartwork"), 1) | dict.fromkeys(
    ("folder", "front", "artwork", "albumart"), 2
)


def _name_key(value):
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def _cover_candidates(folder):
    name = _name_key(folder.name)
    named = {name, *(name + suffix for suffix in _QUALIFIERS)} if name else set()
    matches = [[], [], []]
    with os.scandir(folder) as entries:
        for count, entry in enumerate(entries):
            if count >= 20000:
                return None
            path = Path(entry.name)
            kind = _EXTENSIONS.get(path.suffix.lower())
            if not kind:
                continue
            stem = _name_key(path.stem)
            rank = 0 if stem in named else _CONVENTIONAL_RANK.get(stem)
            if rank is not None and entry.is_file(follow_symlinks=False):
                matches[rank].append((folder / entry.name, kind))
    return next((group for group in matches if group), [])


def _recognizes_image(header, kind):
    if kind == "jpeg":
        return header.startswith(b"\xff\xd8\xff")
    if kind == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    return header.startswith(b"RIFF") and header[8:12] == b"WEBP"


def _mapped_library_boundary(library_root, indexed, source, routes):
    if not _safe_absolute(library_root) or not indexed.is_relative_to(library_root):
        return None
    if source == indexed:
        return library_root
    for _, original, replacement in routes:
        if not original or not replacement:
            continue
        old, new = Path(original), Path(replacement)
        if (not _safe_absolute(old) or not _safe_absolute(new) or not indexed.is_relative_to(old)
                or new / indexed.relative_to(old) != source):
            continue
        if old.is_relative_to(library_root):
            return new
        if library_root.is_relative_to(old):
            return new / library_root.relative_to(old)
    return None


def package_cover(database, file_id):
    if type(file_id) is not int or file_id <= 0:
        return None
    try:
        uri = Path(database).absolute().as_uri() + "?mode=ro"
        # Release the catalog connection before any network drive probes.
        with closing(sqlite3.connect(uri, uri=True, timeout=.2)) as connection:
            row = connection.execute(
                "SELECT l.root_path FROM audio_files a JOIN libraries l ON l.id=a.library_id "
                "WHERE a.id=? AND a.available=1", (file_id,),
            ).fetchone()
            routes = read_routes(connection, file_id) if row else []
        if not routes or not row[0]:
            return None
        source = resolve_source(routes)
        boundary = _mapped_library_boundary(Path(row[0]), Path(routes[0][0]), source, routes)
        if boundary is None:
            return None
        root, folder = boundary.resolve(strict=True), source.resolve(strict=True).parent
        for _ in range(12):
            if not folder.is_relative_to(root) or not folder.name:
                break
            matches = _cover_candidates(folder)
            if matches is None or len(matches) > 1:
                break
            if matches:
                path, kind = matches[0]
                if path.resolve(strict=True).parent != folder or path.stat().st_size > _MAX_IMAGE_BYTES:
                    return None
                with path.open("rb") as file:
                    payload = file.read(_MAX_IMAGE_BYTES + 1)
                if len(payload) > _MAX_IMAGE_BYTES or not _recognizes_image(payload[:12], kind):
                    return None
                image = base64.b64encode(payload).decode("ascii")
                return {"packageName": folder.name, "src": f"data:image/{kind};base64,{image}"}
            if folder == root:
                break
            folder = folder.parent
    except (OSError, sqlite3.Error, ValueError):
        pass
    return None

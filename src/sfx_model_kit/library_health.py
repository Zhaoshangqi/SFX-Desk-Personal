"""Read-only evidence for a bounded page of one registered material library."""

import hashlib
import os
import sqlite3
import stat
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from time import monotonic

from .request_context import checkpoint
from .source_path import _components, _safe_absolute


MAX_PAGE = 100
DEFAULT_PAGE = 50
MAX_PATH = 4096
MAX_ALIASES = 24
MAX_PROBES = 160
SOFT_SECONDS = 3
MAX_HASH_FILES = 12
MAX_HASH_FILE_BYTES = 16 * 1024 * 1024
MAX_HASH_TOTAL_BYTES = 48 * 1024 * 1024
STATUSES = ("original", "remapped", "missing", "inconclusive")


def _path(value):
    if not isinstance(value, str) or not value or len(value) > MAX_PATH or "\0" in value:
        return None
    path = Path(value)
    if not _safe_absolute(path):
        return None
    if os.name == "nt" and (path.drive.startswith(("\\\\?\\", "\\\\.\\")) or path.is_reserved()):
        return None
    return path


def _relative_parts(path, root):
    parts, prefix = _components(path), _components(root)
    if len(prefix) < len(parts) and parts[:len(prefix)] == prefix:
        return path.parts[len(prefix):]
    return None


class _Probes:
    def __init__(self):
        self.used = 0
        self.limited = False
        self.deadline = monotonic() + SOFT_SECONDS
        self.directories = {}

    def stat(self, path):
        checkpoint()
        if path is None:
            return "inconclusive", None
        if self.used >= MAX_PROBES or monotonic() >= self.deadline:
            self.limited = True
            return "inconclusive", None
        self.used += 1
        try:
            return "reachable", path.stat()
        except FileNotFoundError as error:
            if getattr(error, "winerror", None) in (None, 2, 3):
                return "absent", None
        except (OSError, ValueError, OverflowError):
            pass
        return "inconclusive", None

    def directory(self, path, *, refresh=False):
        if refresh or path not in self.directories:
            status, info = self.stat(path)
            if status == "absent":
                status = "offline"
            elif info is not None and not stat.S_ISDIR(info.st_mode):
                status = "inconclusive"
            self.directories[path] = status
        return self.directories[path]

    def file(self, path):
        status, info = self.stat(path)
        if info is not None and not stat.S_ISREG(info.st_mode):
            return "inconclusive", None
        return status, info


def _read_page(database, library_id, after_id, limit, preview):
    uri = Path(database).absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as connection:
        connection.execute("PRAGMA temp_store=MEMORY")
        connection.execute("BEGIN")
        library = connection.execute(
            "SELECT substr(root_path,1,?) FROM libraries WHERE id=?", (MAX_PATH + 1, library_id)
        ).fetchone()
        if library is None:
            raise ValueError("Unknown material library")
        rows = connection.execute(
            "SELECT a.id, substr(a.path,1,?), a.size_bytes, d.duration_ms "
            "FROM audio_files AS a LEFT JOIN audio_details AS d ON d.file_id=a.id "
            "WHERE a.library_id=? AND a.id>? ORDER BY a.id LIMIT ?",
            (MAX_PATH + 1, library_id, after_id, limit + 1),
        ).fetchall()
        aliases = [] if preview else connection.execute(
            "SELECT substr(original_root,1,?), substr(replacement_root,1,?) "
            "FROM path_aliases WHERE library_id=? ORDER BY original_root COLLATE BINARY LIMIT ?",
            (MAX_PATH + 1, MAX_PATH + 1, library_id, MAX_ALIASES + 1),
        ).fetchall()
    return library[0], rows[:limit], rows[limit - 1][0] if len(rows) > limit else None, aliases


def _check_source(probes, source, root, root_status, routes, routes_complete, *, preview):
    if root is None or source is None or _relative_parts(source, root) is None:
        return "inconclusive", None, None, "outside_registered_root"

    original_status = "inconclusive"
    if root_status == "reachable":
        if preview:
            # Dry-run checks only the proposed path, not the current file.
            original_status = "absent"
        else:
            original_status, info = probes.file(source)
            if info is not None:
                return "original", source, info, None

    if not routes_complete:
        return "inconclusive", None, None, "mappings_unchecked"
    uncertain = original_status != "absent"
    for original, replacement in routes:
        suffix = _relative_parts(source, original)
        if suffix is None:
            continue
        if probes.directory(replacement) != "reachable":
            uncertain = True
            continue
        candidate = _path(str(replacement.joinpath(*suffix)))
        status, info = probes.file(candidate)
        if info is not None:
            return "remapped", candidate, info, None
        uncertain |= status != "absent"
    if uncertain:
        return "inconclusive", None, None, "source_unconfirmed"
    return "missing", None, None, None


def _file_version(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _local_hash_path(path, root):
    try:
        # Do not hash files routed outside the registered tree or on a remote Windows volume.
        if os.name == "nt":
            from ctypes import windll

            if windll.kernel32.GetDriveTypeW(root.anchor) != 3:  # DRIVE_FIXED
                return None
        real = path.resolve(strict=True)
        if _relative_parts(real, root.resolve(strict=True)) is None:
            return None
        if os.name == "nt" and windll.kernel32.GetDriveTypeW(real.anchor) != 3:
            return None
        return real
    except (OSError, RuntimeError, ValueError):
        return None


def _hash_file(path, info, deadline):
    digest = hashlib.sha256()
    try:
        with path.open("rb", buffering=0) as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or _file_version(info) != _file_version(before):
                return None
            remaining = before.st_size
            while remaining:
                checkpoint()
                if monotonic() >= deadline:
                    return None
                chunk = stream.read(min(remaining, 256 * 1024))
                if not chunk:
                    return None
                digest.update(chunk)
                remaining -= len(chunk)
            if _file_version(before) == _file_version(os.fstat(stream.fileno())):
                return digest.digest()
    except OSError:
        pass
    return None


def _groups(buckets):
    return [members for members in buckets.values() if len(members) > 1]


def _duplicates(rows, originals, root, deadline, verify_exact):
    suspect = defaultdict(list)
    for row in rows:
        size, duration = row["size_bytes"], row["duration_ms"]
        if type(size) is int and size > 0 and type(duration) is int and duration > 0:
            suspect[size, duration // 100].append(row["file_id"])
    exact = defaultdict(list)
    attempted = verified = charged_bytes = 0
    limited = False
    if verify_exact:
        for file_id, path, info in originals:
            size = info.st_size
            if attempted >= MAX_HASH_FILES or monotonic() >= deadline:
                limited = True
                break
            if size <= 0 or size > MAX_HASH_FILE_BYTES or size + charged_bytes > MAX_HASH_TOTAL_BYTES:
                limited = True
                continue
            attempted += 1
            charged_bytes += size
            real = _local_hash_path(path, root)
            digest = _hash_file(real, info, deadline) if real is not None else None
            if digest is not None:
                verified += 1
                exact[size, digest].append(file_id)
        limited |= monotonic() >= deadline
    return {
        "suspect_groups": _groups(suspect),
        "exact_groups": _groups(exact),
        "hash": {
            "requested": verify_exact, "attempted": attempted, "verified": verified,
            "eligible": len(originals), "limited": limited,
        },
    }


def _report(database, library_id, after_id, limit, verify_exact, replacement_root):
    if not isinstance(library_id, str) or not library_id or len(library_id) > 256:
        raise ValueError("Invalid material library ID")
    if type(after_id) is not int or not 0 <= after_id <= 2**63 - 1:
        raise ValueError("Invalid health page cursor")
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError(f"Health page size must be between 1 and {MAX_PAGE}")
    if type(verify_exact) is not bool:
        raise ValueError("Invalid exact verification option")
    preview = replacement_root is not None
    root_text, indexed, next_after_id, aliases = _read_page(database, library_id, after_id, limit, preview)
    root = _path(root_text)
    routes_complete = len(aliases) <= MAX_ALIASES
    routes = []
    if preview:
        if root is None or _components(root) == _components(replacement_root):
            raise ValueError("Mapping preview requires distinct absolute source and replacement roots")
        routes = [(root, replacement_root)]
    elif routes_complete:
        for source_text, target_text in aliases:
            source = _path(source_text)
            if source is not None:
                routes.append((source, _path(target_text)))
            elif len(source_text) > MAX_PATH:
                routes_complete = False
        # Match playback's longest component-prefix first and binary order for ties.
        routes.sort(key=lambda route: -len(route[0].parts))

    probes = _Probes()
    root_status = probes.directory(root)
    proposed_status = probes.directory(replacement_root) if preview else None
    rows, originals = [], []
    for file_id, indexed_path, size, duration in indexed:
        source = _path(indexed_path)
        suffix = _relative_parts(source, root) if preview and source is not None else None
        proposed = _path(str(replacement_root.joinpath(*suffix))) if suffix is not None else None
        outcome, resolved, info, reason = _check_source(
            probes, source, root, root_status, routes, routes_complete, preview=preview,
        )
        rows.append({
            "file_id": file_id, "indexed_path": indexed_path[:MAX_PATH],
            "status": outcome, "resolved_path": str(resolved) if resolved is not None else None,
            "proposed_path": str(proposed) if proposed is not None else None,
            "reason": reason, "size_bytes": size, "duration_ms": duration,
        })
        if outcome == "original":
            originals.append((file_id, resolved, info))

    if any(row["status"] == "missing" for row in rows):
        root_status = probes.directory(root, refresh=True)
        rechecked = {root: root_status}
        for row in rows:
            if row["status"] != "missing":
                continue
            source = Path(row["indexed_path"])
            reachable = root_status == "reachable"
            for original, target in routes:
                if _relative_parts(source, original) is not None:
                    if target not in rechecked:
                        rechecked[target] = probes.directory(target, refresh=True)
                    reachable &= rechecked[target] == "reachable"
            if not reachable:
                row.update(status="inconclusive", reason="source_unconfirmed")
        if preview:
            proposed_status = rechecked.get(replacement_root, proposed_status)
    return {
        "library_id": library_id, "after_id": after_id, "next_after_id": next_after_id,
        "root": {"path": root_text[:MAX_PATH], "status": root_status},
        "rows": rows, "counts": {key: sum(row["status"] == key for row in rows) for key in STATUSES},
        "probes": {"used": probes.used, "limited": probes.limited or not routes_complete},
        "mapping": {"original_root": root_text, "replacement_root": str(replacement_root), "status": proposed_status}
        if preview else None,
        "duplicates": None if preview else _duplicates(rows, originals, root, probes.deadline, verify_exact),
    }


def library_health(database, library_id, after_id=0, limit=DEFAULT_PAGE, verify_exact=False):
    return _report(database, library_id, after_id, limit, verify_exact, None)


def preview_library_mapping(database, library_id, replacement_root, after_id=0, limit=DEFAULT_PAGE):
    target = _path(replacement_root)
    if target is None:
        raise ValueError("Replacement root must be a safe absolute path")
    return _report(database, library_id, after_id, limit, False, target)

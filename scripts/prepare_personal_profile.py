import sys

sys.dont_write_bytecode = True

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from contextlib import closing, contextmanager, ExitStack
from ctypes import wintypes
from pathlib import Path

from quality_source_snapshot import capture_sqlite_snapshot, plain_path


@contextmanager
def readonly_ownership(source):
    if os.name != "nt":
        raise OSError("Profile capture requires Windows ownership checks")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    with ExitStack() as stack:
        for name in (".desktop-owner.lock", ".worker-owner.lock"):
            path = plain_path(Path(source) / name)
            handle = kernel.CreateFileW(str(path), 0x80000000, 0x1, None, 3, 0, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            stack.callback(kernel.CloseHandle, handle)
        yield


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def remap_owned_paths(database, source, destination, staging):
    changes = 0
    with closing(sqlite3.connect(database)) as connection, connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Copied profile database failed quick_check")
        for row in connection.execute("SELECT id,matrix_path,ids_path FROM vector_generations").fetchall():
            mapped = []
            for value in row[1:]:
                relative = plain_path(value).relative_to(source)
                if not (staging / relative).is_file():
                    raise FileNotFoundError(staging / relative)
                mapped.append(str(destination / relative))
            connection.execute("UPDATE vector_generations SET matrix_path=?,ids_path=? WHERE id=?", (*mapped, row[0]))
            changes += 1
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='preview_cache'").fetchone():
            for row in connection.execute("SELECT rowid,proxy_path FROM preview_cache").fetchall():
                if row[1] and Path(row[1]).is_relative_to(source):
                    connection.execute("UPDATE preview_cache SET proxy_path=? WHERE rowid=?", (str(destination / Path(row[1]).relative_to(source)), row[0]))
    return changes


def prepare_profile(source, destination):
    source = plain_path(source)
    destination = plain_path(destination)
    if source == destination or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("Source and destination must be separate profiles")
    if destination.drive.casefold() == "c:":
        raise ValueError("The personal profile must not be placed on C")
    if destination.exists():
        raise FileExistsError(destination)
    if not (source / "app.sqlite3").is_file():
        raise FileNotFoundError(source / "app.sqlite3")
    staging = destination.with_name(destination.name + ".staging-" + uuid.uuid4().hex)
    report = {"version": 1, "source": str(source), "destination": str(destination), "status": "incomplete", "files": {}, "sqliteSnapshots": {}}
    with readonly_ownership(source):
        entries = [plain_path(path) for path in source.rglob("*")]
        sqlite_files = {path for path in entries if path.is_file() and path.suffix in (".sqlite3", ".db")}
        sidecars = {Path(str(path) + suffix) for path in sqlite_files for suffix in ("-wal", "-shm", "-journal")}
        staging.mkdir(parents=True, exist_ok=False)
        for path in entries:
            relative = path.relative_to(source)
            if relative.as_posix() in (".desktop-owner.lock", ".worker-owner.lock") or path in sidecars:
                continue
            target = staging / relative
            if path.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif path in sqlite_files:
                snapshot = capture_sqlite_snapshot(path, target)
                report["sqliteSnapshots"][str(relative)] = snapshot
                for suffix, details in snapshot["files"].items():
                    if details is not None:
                        report["files"][str(relative) + suffix] = details["sha256"]
                        if suffix != "-shm" and checksum(Path(str(target) + suffix)) != details["sha256"]:
                            raise ValueError("Copied SQLite bytes differ from pinned source")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                before = checksum(path)
                shutil.copyfile(path, target)
                if before != checksum(target) or before != checksum(path):
                    raise ValueError("Source changed while copying profile")
                report["files"][str(relative)] = before
        report["remappedGenerations"] = remap_owned_paths(staging / "app.sqlite3", source, destination, staging)
        for relative, expected in report["files"].items():
            if checksum(source / relative) != expected:
                raise ValueError("Original profile changed during preparation")
        report["status"] = "ready"
        (staging / "profile-copy-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(destination)
    return report


def main():
    parser = argparse.ArgumentParser(description="Copy a closed personal profile without modifying its original")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    if not plain_path(arguments.source).is_relative_to(project) or not plain_path(arguments.destination).is_relative_to(project / "personal-data"):
        parser.error("CLI source must be in this project; destination must be in personal-data")
    if not arguments.apply:
        print(json.dumps({"source": str(arguments.source), "destination": str(arguments.destination), "mode": "dry-run"}, ensure_ascii=False))
        return
    report = prepare_profile(arguments.source, arguments.destination)
    print(json.dumps({key: value for key, value in report.items() if key not in ("files", "sqliteSnapshots")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

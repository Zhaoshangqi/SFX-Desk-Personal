import sys

sys.dont_write_bytecode = True

import ctypes
import hashlib
import os
import stat
from contextlib import ExitStack
from ctypes import wintypes
from pathlib import Path


def plain_path(value):
    path = Path(os.path.abspath(value))
    for entry in (path, *path.parents):
        try:
            details = entry.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024):
            raise PermissionError("Linked or redirected paths are forbidden")
        if stat.S_ISREG(details.st_mode) and details.st_nlink != 1:
            raise PermissionError("Hardlinked files are forbidden")
    return path


def capture_sqlite_snapshot(source, destination=None):
    if os.name != "nt":
        raise OSError("Pinned source capture requires Windows sharing checks")
    source = plain_path(source)
    destination = plain_path(destination) if destination is not None else None
    suffixes = ("", "-wal", "-journal", "-shm")
    paths = {suffix: plain_path(str(source) + suffix) for suffix in suffixes}
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination is not None:
        for suffix in suffixes:
            target = plain_path(str(destination) + suffix)
            if target.exists():
                raise FileExistsError(target)
        destination.parent.mkdir(parents=True, exist_ok=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    read_file = kernel.ReadFile
    read_file.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    read_file.restype = wintypes.BOOL
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    existing = {suffix: path.is_file() for suffix, path in paths.items()}
    manifest = {"source": str(source), "strategy": "GENERIC_READ with FILE_SHARE_READ holds deny-write/delete handles for all existing files; destination alone rebuilds SHM", "files": {}}
    with ExitStack() as stack:
        handles = {}
        for suffix, path in paths.items():
            if not existing[suffix]:
                continue
            handle = create_file(str(path), 0x80000000, 0x1, None, 3, 0x08000000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            stack.callback(close_handle, handle)
            handles[suffix] = handle
        for suffix, path in paths.items():
            if suffix not in handles:
                manifest["files"][suffix] = None
                continue
            details = path.stat()
            checksum = hashlib.sha256()
            total = 0
            buffer = ctypes.create_string_buffer(1024 * 1024)
            received = wintypes.DWORD()
            with ExitStack() as output_stack:
                output = output_stack.enter_context(Path(str(destination) + suffix).open("xb")) if destination is not None and suffix != "-shm" else None
                while True:
                    if not read_file(handles[suffix], buffer, len(buffer), ctypes.byref(received), None):
                        raise ctypes.WinError(ctypes.get_last_error())
                    if not received.value:
                        break
                    block = buffer.raw[:received.value]
                    checksum.update(block)
                    total += len(block)
                    if output is not None:
                        output.write(block)
            if total != details.st_size:
                raise OSError("Pinned source size changed")
            manifest["files"][suffix] = {"bytes": total, "modifiedNs": details.st_mtime_ns, "sha256": checksum.hexdigest()}
        if existing != {suffix: path.is_file() for suffix, path in paths.items()}:
            raise OSError("Source sidecar set changed while capturing")
    return manifest

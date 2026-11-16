from __future__ import annotations

import base64
from .local_data_path import local_data_path
import binascii
import copy
import hashlib
import json
import math
import os
import re
import stat
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


CHUNK_BYTES = 196608
MAX_SOURCE_BYTES = 30 * 1024**2
MAX_UPLOADS = 4
MAX_NAME_UNITS = 255
SUFFIXES = {".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg"}
TERMINAL = {"completed", "failed", "cancelled"}
MARKER = ".owner.json"
MARKER_BYTES = 8192
FORMAT = "sfx-reference-uploads-v1"


def _identity(info) -> list[int]:
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", 0)]


def _snapshot(info) -> tuple:
    return (*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _check_info(info, directory: bool) -> None:
    linked = stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)
    if (
        linked or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
        or not info.st_ino or (not directory and info.st_nlink != 1)
    ):
        raise RuntimeError("Upload ownership requires unlinked regular files and real directories")


def _windows_api():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel.SetFileInformationByHandle.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


@contextmanager
def _handle(path: Path, *, directory=False, writable=False, create=False, delete=False):
    if os.name == "nt":
        import ctypes
        import msvcrt

        kernel = _windows_api()
        access = 0x80 if directory else 0x80000000
        access |= (0x40000000 if writable else 0) | (0x10000 if delete else 0)
        sharing = 3 if directory else 1
        handle = kernel.CreateFileW(str(path), access, sharing, None, 1 if create else 3,
                                    0x02000000 | 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            descriptor = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDWR if writable else os.O_RDONLY))
        except BaseException:
            kernel.CloseHandle(handle)
            raise
    else:
        flags = (os.O_RDWR if writable else os.O_RDONLY) | getattr(os, "O_NOFOLLOW", 0)
        flags |= getattr(os, "O_NONBLOCK", 0)
        if directory:
            flags |= getattr(os, "O_DIRECTORY", 0)
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        descriptor = os.open(path, flags, 0o600)
    try:
        actual = os.fstat(descriptor)
        current = path.lstat()
        _check_info(actual, directory)
        _check_info(current, directory)
        if _identity(actual) != _identity(current):
            raise RuntimeError("Upload path identity changed while opening")
        yield descriptor
    finally:
        os.close(descriptor)


def _delete_handle(path: Path, descriptor: int, *, directory=False) -> None:
    if os.name == "nt":
        import ctypes
        import msvcrt

        disposition = ctypes.c_ubyte(1)
        if not _windows_api().SetFileInformationByHandle(
            msvcrt.get_osfhandle(descriptor), 4, ctypes.byref(disposition), ctypes.sizeof(disposition),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        if _identity(path.lstat()) != _identity(os.fstat(descriptor)):
            raise RuntimeError("Upload cleanup refused a changed identity")
        if directory:
            path.rmdir()
        else:
            path.unlink()


def _json_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _read_marker(descriptor: int) -> dict:
    before = os.fstat(descriptor)
    if not 0 < before.st_size <= MARKER_BYTES:
        raise RuntimeError("Invalid upload ownership marker size")
    os.lseek(descriptor, 0, os.SEEK_SET)
    content = os.read(descriptor, MARKER_BYTES + 1)
    try:
        marker = json.loads(content)
    except (ValueError, UnicodeError) as error:
        raise RuntimeError("Invalid upload ownership marker") from error
    if (
        not isinstance(marker, dict) or content != _json_bytes(marker)
        or marker.get("format") != FORMAT or marker.get("marker") != _identity(before)
        or _snapshot(before) != _snapshot(os.fstat(descriptor))
    ):
        raise RuntimeError("Upload ownership marker identity changed or is invalid")
    return marker


def _write_all(descriptor: int, content: bytes) -> None:
    remaining = memoryview(content)
    while remaining:
        written = os.write(descriptor, remaining)
        if written <= 0:
            raise OSError("Upload write made no progress")
        remaining = remaining[written:]


def _create_marker(directory: Path, values: dict) -> dict:
    with _handle(directory / MARKER, create=True, writable=True) as descriptor:
        marker = {"format": FORMAT, **values, "marker": _identity(os.fstat(descriptor))}
        _write_all(descriptor, _json_bytes(marker))
        os.fsync(descriptor)
    return marker


def _display_name(value) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_NAME_UNITS or value.endswith((" ", ".")):
        raise ValueError("Reference file name must be a nonempty bounded leaf display name")
    try:
        units = len(value.encode("utf-16-le")) // 2
    except UnicodeError as error:
        raise ValueError("Reference file name must contain valid Unicode") from error
    if (
        units > MAX_NAME_UNITS or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]', value)
        or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])",
                        value.partition(".")[0].rstrip(" "))
        or Path(value).suffix.lower() not in SUFFIXES
    ):
        raise ValueError("Reference file name must be a valid audio leaf name, not a path or device")
    return value


@dataclass
class _Upload:
    token: str
    directory: Path
    marker: dict
    file_name: str
    size: int
    touched: float
    offset: int = 0
    digest: object = field(default_factory=hashlib.sha256)
    boundaries: bytearray = field(default_factory=bytearray)
    sealed: dict | None = None
    job_id: str | None = None
    released: bool = False
    starting: bool = False
    uncertain: bool = False
    invalid: bool = False

    @property
    def path(self) -> Path:
        return self.directory / self.marker["source"]["name"]


class ReferenceUploads:
    """Bounded temporary File ingress under one exclusive worker data-root owner.

    begin returns {token, fileName, size, chunkBytes}; append returns {token, offset}
    with the total acknowledged offset, including on an exact earlier-chunk retry.
    seal returns a detached {token, path, fileName, size, sha256} descriptor.
    start calls starter(str_path, original_display_name) once after admission and
    subsequently returns job_status(id). Both callbacks must be quick; starter
    must raise only when no job was admitted. A malformed return is quarantined,
    not retried or deleted, because admission can no longer be determined safely.

    job_status must raise KeyError only for an evicted/unknown job. Other failures
    and unknown states retain the source. Completed claims survive idle TTL for
    audition until release or eviction. release returns {released: True, pending}
    plus jobId only for this token's known claim. Released means accepted logical
    release; pending means retained for deferred cleanup. The token is immediately
    revoked, without cancelling the preparation job.
    Cleanup rechecks status on public operations, including repeated close calls.

    Unknown/released/expired tokens raise KeyError; bad input/state raises
    ValueError; closed/capacity/ownership errors raise RuntimeError (I/O failures
    may raise OSError). The caller owns the data-root lock, job cancellation and
    shutdown ordering. Recovery requires the previous exclusive owner and all
    its source readers to be gone; tokens never resume across owners.

    Windows handles pin ancestors and delete only the verified file object.
    The portable fallback requires externally serialized filesystem mutation.
    Unmarked/invalid crash remnants are retained and consume admission capacity;
    they are never recursively removed or adopted. No model or polling thread
    is created. Chunk-boundary bookkeeping is at most 3.75 MiB per 30 MiB source.
    """

    def __init__(
        self, data_root: Path, *, job_status: Callable[[str], dict], max_uploads=4,
        ttl_seconds=300, monotonic: Callable[[], float] = time.monotonic,
    ):
        self.data_root = Path(data_root)
        if (
            not local_data_path(self.data_root)
        ):
            raise ValueError("Reference uploads require an absolute canonical local data root")
        if type(max_uploads) is not int or not 1 <= max_uploads <= MAX_UPLOADS:
            raise ValueError("Upload capacity must be an integer between one and four")
        if type(ttl_seconds) not in (int, float) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("Upload TTL must be a finite positive number")
        if not callable(job_status) or not callable(monotonic):
            raise ValueError("Upload status and clock must be callable")
        self._job_status = job_status
        self._max_uploads = max_uploads
        self._ttl = ttl_seconds
        self._monotonic = monotonic
        self._lock = threading.RLock()
        self._closed = False
        self._uploads: dict[str, _Upload] = {}
        self._foreign_slots = 0
        self._root = self.data_root / "cache" / "reference-uploads"
        self._chain = {}
        with ExitStack() as pins:
            for path in [*reversed(self._root.parents), self._root]:
                created = False
                try:
                    path.lstat()
                except FileNotFoundError:
                    path.mkdir(mode=0o700)
                    created = True
                descriptor = pins.enter_context(_handle(path, directory=True))
                self._chain[path] = _identity(os.fstat(descriptor))
            root_values = {"kind": "root", "directory": self._chain[self._root],
                           "parents": list(self._chain.values())[:-1]}
            if created:
                self._root_marker = _create_marker(self._root, root_values)
            else:
                try:
                    with _handle(self._root / MARKER) as descriptor:
                        self._root_marker = _read_marker(descriptor)
                except (OSError, RuntimeError) as error:
                    raise RuntimeError("Refusing an unmarked or replaced private upload root") from error
                expected = {"format": FORMAT, **root_values, "marker": self._root_marker.get("marker")}
                if _json_bytes(expected) != _json_bytes(self._root_marker):
                    raise RuntimeError("Private upload root identity changed")
            self._recover()

    @contextmanager
    def _guard(self, *, closing=False):
        with self._lock, ExitStack() as pins:
            if self._closed and not closing:
                raise RuntimeError("Reference uploads are closed")
            for path, identity in self._chain.items():
                descriptor = pins.enter_context(_handle(path, directory=True))
                if _identity(os.fstat(descriptor)) != identity:
                    raise RuntimeError("Private upload ancestor identity changed")
            descriptor = pins.enter_context(_handle(self._root / MARKER))
            if _read_marker(descriptor) != self._root_marker:
                raise RuntimeError("Private upload root marker changed")
            yield

    @contextmanager
    def _source(self, upload: _Upload, *, writable=False):
        with _handle(upload.directory, directory=True) as directory:
            if _identity(os.fstat(directory)) != upload.marker["directory"]:
                raise RuntimeError("Upload directory identity changed")
            with _handle(upload.directory / MARKER) as marker:
                if _read_marker(marker) != upload.marker:
                    raise RuntimeError("Upload marker changed")
                with _handle(upload.path, writable=writable) as descriptor:
                    if _identity(os.fstat(descriptor)) != upload.marker["source"]["identity"]:
                        raise RuntimeError("Upload source identity changed")
                    yield descriptor

    def _recover(self) -> None:
        for directory in self._root.iterdir():
            if directory.name == MARKER:
                continue
            if not re.fullmatch("u-[0-9a-f]{32}", directory.name):
                self._foreign_slots += 1
                continue
            try:
                with _handle(directory, directory=True) as descriptor:
                    identity = _identity(os.fstat(descriptor))
                    with _handle(directory / MARKER) as marker_descriptor:
                        marker = _read_marker(marker_descriptor)
                    source = marker.get("source")
                    if (
                        set(marker) != {"format", "kind", "root", "directory", "marker", "source"}
                        or marker["kind"] != "upload" or marker["root"] != self._chain[self._root]
                        or marker["directory"] != identity or not isinstance(source, dict)
                        or set(source) != {"name", "identity"}
                        or source["name"] not in {"input" + suffix for suffix in SUFFIXES}
                    ):
                        raise RuntimeError("Invalid upload recovery marker")
                self._remove(_Upload("", directory, marker, "", 0, 0))
            except (OSError, RuntimeError, ValueError, TypeError):
                self._foreign_slots += 1

    def _remove(self, upload: _Upload) -> None:
        with _handle(upload.directory, directory=True, delete=True) as directory:
            if _identity(os.fstat(directory)) != upload.marker["directory"]:
                raise RuntimeError("Upload cleanup refused a replaced directory identity")
            with _handle(upload.directory / MARKER, delete=True) as marker:
                if _read_marker(marker) != upload.marker:
                    raise RuntimeError("Upload cleanup refused a changed marker")
                names = {path.name for path in upload.directory.iterdir()}
                if not names <= {MARKER, upload.path.name}:
                    raise RuntimeError("Upload cleanup refused foreign directory entries")
                if upload.path.name in names:
                    with _handle(upload.path, delete=True) as source:
                        if _identity(os.fstat(source)) != upload.marker["source"]["identity"]:
                            raise RuntimeError("Upload cleanup refused a replaced source identity")
                        _delete_handle(upload.path, source)
                _delete_handle(upload.directory / MARKER, marker)
            _delete_handle(upload.directory, directory, directory=True)

    def _claim_state(self, upload: _Upload) -> str:
        try:
            job = self._job_status(upload.job_id)
        except KeyError:
            return "evicted"
        except Exception:
            return "active"
        if (
            isinstance(job, dict) and job.get("id") == upload.job_id
            and isinstance(job.get("state"), str) and job["state"] in TERMINAL
        ):
            return "terminal"
        return "active"

    def _cleanup(self, *, closing=False) -> None:
        now = self._monotonic()
        failures = []
        for token, upload in list(self._uploads.items()):
            if upload.starting or upload.uncertain:
                continue
            if upload.job_id is not None:
                state = self._claim_state(upload)
                remove = state == "evicted" or (state == "terminal" and (closing or upload.released))
            else:
                remove = closing or upload.released or now - upload.touched >= self._ttl
            if remove:
                try:
                    self._remove(upload)
                    del self._uploads[token]
                except (OSError, RuntimeError) as error:
                    failures.append(str(error))
        if failures:
            raise RuntimeError("Upload cleanup refused or failed: " + "; ".join(failures))

    def _get(self, token, *, releasing=False) -> _Upload:
        if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
            raise KeyError("Unknown reference upload token")
        upload = self._uploads.get(token)
        if upload is None or upload.released:
            raise KeyError("Unknown, expired or released reference upload token")
        if upload.invalid and not releasing:
            raise RuntimeError("Upload became invalid after an I/O failure; release it")
        return upload

    def begin(self, file_name, size) -> dict:
        with self._guard():
            self._cleanup()
            name = _display_name(file_name)
            if type(size) is not int or not 0 < size <= MAX_SOURCE_BYTES:
                raise ValueError("Reference upload size must be an integer from one byte to 30 MiB")
            if len(self._uploads) + self._foreign_slots >= self._max_uploads:
                raise RuntimeError("Reference upload capacity limit reached")
            token = uuid.uuid4().hex
            directory = self._root / ("u-" + token)
            directory.mkdir(mode=0o700)
            self._foreign_slots += 1
            with _handle(directory, directory=True) as directory_descriptor:
                path = directory / ("input" + Path(name).suffix.lower())
                with _handle(path, create=True, writable=True) as descriptor:
                    source_identity = _identity(os.fstat(descriptor))
                marker = _create_marker(directory, {
                    "kind": "upload", "root": self._chain[self._root],
                    "directory": _identity(os.fstat(directory_descriptor)),
                    "source": {"name": path.name, "identity": source_identity},
                })
            upload = _Upload(token, directory, marker, name, size, self._monotonic(),
                             boundaries=bytearray((size + 8) // 8))
            upload.boundaries[0] = 1
            self._uploads[token] = upload
            self._foreign_slots -= 1
            return {"token": token, "fileName": name, "size": size, "chunkBytes": CHUNK_BYTES}

    @staticmethod
    def _is_retry(upload: _Upload, offset: int, length: int) -> bool:
        end = offset + length
        if end > upload.offset:
            return False
        boundaries = upload.boundaries
        if not (boundaries[offset // 8] & (1 << (offset % 8)) and boundaries[end // 8] & (1 << (end % 8))):
            return False
        for byte_index in range((offset + 1) // 8, (end - 1) // 8 + 1):
            low = max(offset + 1 - byte_index * 8, 0)
            high = min(end - byte_index * 8, 8)
            if boundaries[byte_index] & (((1 << high) - 1) ^ ((1 << low) - 1)):
                return False
        return True

    def append(self, token, offset, data) -> dict:
        with self._guard():
            self._cleanup()
            upload = self._get(token)
            if upload.sealed is not None or upload.starting or upload.uncertain:
                raise ValueError("Only an unsealed upload accepts chunks")
            if type(offset) is not int or not 0 <= offset <= upload.offset:
                raise ValueError("Upload offset must be the next integer offset or an exact chunk retry")
            if not isinstance(data, str) or not 0 < len(data) <= 4 * ((CHUNK_BYTES + 2) // 3):
                raise ValueError("Upload chunk must be bounded strict base64 text")
            try:
                decoded = base64.b64decode(data, validate=True)
            except (ValueError, binascii.Error) as error:
                raise ValueError("Upload chunk must be strict base64") from error
            if not 0 < len(decoded) <= CHUNK_BYTES or base64.b64encode(decoded).decode("ascii") != data:
                raise ValueError("Upload chunk must be nonempty canonical bounded base64")
            if offset + len(decoded) > upload.size:
                raise ValueError("Upload chunk exceeds the declared size")
            retry = offset < upload.offset
            if retry and not self._is_retry(upload, offset, len(decoded)):
                raise ValueError("Upload retry changed the acknowledged chunk boundaries")
            with self._source(upload, writable=True) as descriptor:
                if os.fstat(descriptor).st_size != upload.offset:
                    raise RuntimeError("Upload disk size changed")
                os.lseek(descriptor, offset, os.SEEK_SET)
                if retry:
                    if os.read(descriptor, len(decoded)) != decoded:
                        raise ValueError("Upload retry changed the acknowledged chunk bytes")
                else:
                    try:
                        _write_all(descriptor, decoded)
                    except BaseException:
                        try:
                            os.ftruncate(descriptor, upload.offset)
                        except OSError:
                            upload.invalid = True
                        raise
                    upload.digest.update(decoded)
                    upload.offset += len(decoded)
                    upload.boundaries[upload.offset // 8] |= 1 << (upload.offset % 8)
            upload.touched = self._monotonic()
            return {"token": token, "offset": upload.offset}

    def _verify(self, upload: _Upload, descriptor: int, *, sync=False) -> str:
        before = os.fstat(descriptor)
        if upload.offset != upload.size or before.st_size != upload.size:
            raise ValueError("Upload is incomplete or disk size changed")
        if sync:
            os.fsync(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        total = 0
        while True:
            block = os.read(descriptor, CHUNK_BYTES)
            if not block:
                break
            total += len(block)
            if total > upload.size:
                raise RuntimeError("Upload changed while verifying disk hash")
            digest.update(block)
        if (
            total != upload.size or digest.digest() != upload.digest.digest()
            or _snapshot(before) != _snapshot(os.fstat(descriptor))
            or _snapshot(before) != _snapshot(upload.path.lstat())
        ):
            raise RuntimeError("Upload disk hash or identity changed")
        return digest.hexdigest()

    def seal(self, token) -> dict:
        with self._guard():
            self._cleanup()
            upload = self._get(token)
            with self._source(upload, writable=True) as descriptor:
                digest = self._verify(upload, descriptor, sync=True)
            if upload.sealed is None:
                upload.sealed = {"token": token, "path": str(upload.path), "fileName": upload.file_name,
                                 "size": upload.size, "sha256": digest}
            upload.touched = self._monotonic()
            return dict(upload.sealed)

    def start(self, token, starter: Callable[[str, str], dict]) -> dict:
        with self._guard():
            self._cleanup()
            upload = self._get(token)
            if upload.starting or upload.uncertain:
                raise RuntimeError("Upload starter admission is already in progress or uncertain")
            if upload.job_id is not None:
                return copy.deepcopy(self._job_status(upload.job_id))
            if upload.sealed is None or not callable(starter):
                raise ValueError("Start requires a sealed upload and a callable job starter")
            with self._source(upload) as descriptor:
                self._verify(upload, descriptor)
                upload.starting = True
                try:
                    job = starter(str(upload.path), upload.file_name)
                finally:
                    upload.starting = False
                    upload.touched = self._monotonic()
                if not isinstance(job, dict) or not isinstance(job.get("id"), str) or not job["id"]:
                    upload.uncertain = True
                    raise RuntimeError("Upload starter returned no valid job id; source retained")
                upload.job_id = job["id"]
                return copy.deepcopy(job)

    def release(self, token) -> dict:
        with self._guard():
            self._cleanup()
            upload = self._get(token, releasing=True)
            upload.released = True
            self._cleanup()
            result = {"released": True, "pending": token in self._uploads}
            if upload.job_id is not None:
                result["jobId"] = upload.job_id
            return result

    def close(self) -> None:
        with self._guard(closing=True):
            self._closed = True
            self._cleanup(closing=True)

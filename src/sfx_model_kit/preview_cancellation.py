import os
import subprocess
import time

from .request_context import checkpoint


POLL_SECONDS = .05
DECODE_TIMEOUT_SECONDS = 180
STOP_TIMEOUT_SECONDS = 1
STDERR_BYTES = 64 * 1024
STDERR_BLOCK_BYTES = 8192


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _peek_pipe = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    _peek_pipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                          wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD]
    _peek_pipe.restype = wintypes.BOOL
else:
    import select


def _read_available(pipe):
    descriptor = pipe.fileno()
    if os.name == "nt":
        available = wintypes.DWORD()
        if not _peek_pipe(msvcrt.get_osfhandle(descriptor), None, 0, None, ctypes.byref(available), None):
            error = ctypes.get_last_error()
            if error in (109, 232):
                return b""
            raise ctypes.WinError(error)
        block_bytes = min(available.value, STDERR_BLOCK_BYTES)
        if not block_bytes:
            return b""
    else:
        if not select.select([descriptor], [], [], 0)[0]:
            return b""
        block_bytes = STDERR_BLOCK_BYTES
    return os.read(descriptor, block_bytes)


def _drain_stderr(pipe, tail):
    drained = 0
    while drained < STDERR_BYTES:
        checkpoint()
        block = _read_available(pipe)
        if not block:
            break
        overflow = max(0, len(tail) + len(block) - STDERR_BYTES)
        if overflow:
            del tail[:overflow]
        tail.extend(block)
        drained += len(block)
    return drained


def _stop_process(process):
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except OSError:
        if process.poll() is None:
            raise
    try:
        process.wait(timeout=STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            if process.poll() is None:
                raise
        process.wait(timeout=STOP_TIMEOUT_SECONDS)


def run_ffmpeg(command):
    checkpoint()
    deadline = time.monotonic() + DECODE_TIMEOUT_SECONDS
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        bufsize=0, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    errors = bytearray()
    try:
        while True:
            checkpoint()
            returncode = process.poll()
            drained = _drain_stderr(process.stderr, errors)
            checkpoint()
            if returncode is not None:
                if returncode:
                    raise subprocess.CalledProcessError(returncode, command, stderr=bytes(errors))
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, DECODE_TIMEOUT_SECONDS, stderr=bytes(errors))
            if not drained:
                time.sleep(min(POLL_SECONDS, remaining))
    finally:
        try:
            _stop_process(process)
        finally:
            process.stderr.close()

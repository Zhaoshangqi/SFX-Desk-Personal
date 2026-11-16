from __future__ import annotations

import importlib
import json
import math
import subprocess
import sys
import threading
import time


ENTRY_FLAG = '--sfx-isolated-call'
MAX_STDERR_BYTES = 128 * 1024


class ProcessError(RuntimeError):
    pass


class ProcessExitError(ProcessError):
    def __init__(self, returncode, stderr):
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f'Isolated process failed ({returncode}): {stderr.decode("utf-8", errors="replace").strip()}')


def run_process_bounded(command, *, check_cancel=None, timeout=300.0,
                        max_output_bytes=512 * 1024 * 1024):
    """Capture a direct child with bounded pipes; reap it on cancellation or error.

    Commands must not spawn descendants that inherit stdout/stderr. Cancellation
    callbacks must be nonblocking and raise to cancel. No temporary files are used.
    """
    if not math.isfinite(timeout) or timeout <= 0 or max_output_bytes <= 0:
        raise ValueError('Process timeout and output limit must be positive and finite')
    if check_cancel is not None:
        check_cancel()
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    output, errors = bytearray(), bytearray()
    failures = []
    wake = threading.Event()
    readers = []
    deadline = time.monotonic() + timeout

    def drain(stream, buffer, limit, name):
        try:
            while True:
                block = stream.read(64 * 1024)
                if not block:
                    break
                if len(buffer) + len(block) > limit:
                    raise ProcessError(f'Process {name} limit exceeded ({limit} bytes); no partial result returned')
                buffer.extend(block)
        except BaseException as error:
            failures.append(error)
        finally:
            wake.set()

    try:
        for stream, buffer, limit, name in (
            (process.stdout, output, max_output_bytes, 'stdout'),
            (process.stderr, errors, MAX_STDERR_BYTES, 'stderr'),
        ):
            reader = threading.Thread(target=drain, args=(stream, buffer, limit, name), name='sfx-isolated-pipe')
            reader.start()
            readers.append(reader)
        while True:
            if check_cancel is not None:
                check_cancel()
            if failures:
                raise failures[0]
            if process.poll() is not None and not any(reader.is_alive() for reader in readers):
                break
            if time.monotonic() >= deadline:
                raise ProcessError(f'Process timed out after {timeout:g} seconds')
            wake.wait(min(0.05, max(0, deadline - time.monotonic())))
            wake.clear()
        if failures:
            raise failures[0]
        if process.returncode:
            raise ProcessExitError(process.returncode, errors)
        return output, errors
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for reader in readers:
            reader.join()
        process.stdout.close()
        process.stderr.close()


def isolated_command(module, function, payload):
    if not module.startswith('sfx_model_kit.') or function.startswith('__'):
        raise ValueError('Isolated calls must target an internal sfx_model_kit function')
    arguments = [ENTRY_FLAG, module, function, json.dumps(payload, ensure_ascii=True)]
    if getattr(sys, 'frozen', False):
        return [sys.executable, *arguments]
    return [sys.executable, '-B', '-c',
            'from sfx_model_kit.isolated_process import dispatch_main; dispatch_main()',
            *arguments]


def run_isolated(module, function, payload, *, check_cancel=None, timeout=300.0,
                 max_output_bytes=512 * 1024 * 1024):
    """Call an internal function with a JSON payload; it writes bytes to stdout.

    The source interpreter or frozen worker is used, inheriting the caller's
    environment (including TEMP/TMP). No model or desktop worker is initialized
    by this dispatcher. Callers own protocol validation and exit-code handling.
    """
    return run_process_bounded(
        isolated_command(module, function, payload), check_cancel=check_cancel,
        timeout=timeout, max_output_bytes=max_output_bytes,
    )


def dispatch_main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 4 or arguments[0] != ENTRY_FLAG:
        raise ValueError('Invalid isolated call arguments')
    _, module, function, encoded = arguments
    isolated_command(module, function, {})
    getattr(importlib.import_module(module), function)(json.loads(encoded))


if __name__ == '__main__':
    dispatch_main()

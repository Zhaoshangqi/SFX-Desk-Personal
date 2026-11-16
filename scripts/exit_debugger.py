import argparse
import ctypes
import json
import os
import re
from pathlib import Path
import subprocess
import time
import uuid

import psutil


def eligible(executable, parent, expected, owner):
    return Path(executable).resolve() == Path(expected).resolve() and parent == owner


def commands(dump):
    if any(character in str(dump) for character in ('"', ';', '\n', '\r')):
        raise ValueError('Unsafe debugger output path')
    escaped_quote = chr(92) + chr(34)
    capture = f'.echo SFX_EXIT_INTERCEPT; .time; r; ~* kp 30; lm; .dump /m {escaped_quote}{dump.as_posix()}{escaped_quote}; qd'
    return '\n'.join([
        f'sxe -c "{capture.replace("SFX_EXIT_INTERCEPT", "SFX_ACCESS_VIOLATION")}" av',
        f'bu ntdll!RtlExitUserProcess "{capture}"',
        f'bu ntdll!NtTerminateProcess ".if (@rcx == 0xffffffffffffffff) {{ {capture} }} .else {{ .if (@rcx == 0) {{ {capture} }} .else {{ gc }} }}"',
        '.echo SFX_DEBUGGER_READY', 'g',
    ])


def attach(cdb, process, output):
    dump = output / f'pre-exit-{process.pid}.dmp'
    command_file = output / f'commands-{process.pid}.txt'
    command_file.write_text(commands(dump), encoding='ascii')
    log = (output / f'cdb-{process.pid}.log').open('wb')
    debugger = subprocess.Popen(
        [str(cdb), '-pd', '-G', '-nosqm', '-netsyms:no', '-y', str(output / 'symbols'),
         '-p', str(process.pid), '-cf', str(command_file)],
        stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return debugger, log, dump


def detach(debugger, process):
    if debugger.poll() is not None:
        return
    debugger.stdin.write(b'bc *; qd\n')
    debugger.stdin.flush()
    if process.is_running():
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.DebugBreakProcess.argtypes = [ctypes.c_void_p]
        kernel.DebugBreakProcess.restype = ctypes.c_int
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1F0FFF, 0, process.pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not kernel.DebugBreakProcess(handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.CloseHandle(handle)
    debugger.wait(timeout=20)


def monitor(cdb, output, desktop_path, wait_seconds=600):
    output.mkdir(parents=True, exist_ok=False)
    (output / 'symbols').mkdir()
    expected = desktop_path.parent / 'resources/worker/sfx-worker.exe'
    status_path = output / 'status.json'
    deadline = time.monotonic() + wait_seconds
    owner = None
    seen = set()
    attached = None

    def status(state, **details):
        status_path.write_text(json.dumps({'state': state, 'monitorPid': os.getpid(), **details}, indent=2), encoding='utf-8')

    status('waiting_for_desktop')
    try:
        while not (output / 'stop').exists():
            if owner is None:
                for candidate in psutil.process_iter(['pid', 'exe']):
                    if candidate.info['exe'] and Path(candidate.info['exe']).resolve() == desktop_path.resolve():
                        owner = candidate
                        status('desktop_detected', desktopPid=owner.pid)
                        break
                if owner is None and time.monotonic() >= deadline:
                    status('expired_without_desktop')
                    return
            elif not owner.is_running():
                status('desktop_closed')
                return
            if owner is not None and attached is None:
                for candidate in psutil.process_iter(['pid', 'exe', 'ppid']):
                    if candidate.pid not in seen and candidate.info['exe'] and eligible(candidate.info['exe'], candidate.info['ppid'], expected, owner.pid):
                        debugger, log, dump = attach(cdb, candidate, output)
                        attached = (debugger, log, dump, candidate)
                        seen.add(candidate.pid)
                        status('attaching', desktopPid=owner.pid, workerPid=candidate.pid, debuggerPid=debugger.pid)
                        break
            if attached is not None:
                debugger, log, dump, target = attached
                contents = (output / f'cdb-{target.pid}.log').read_text(encoding='utf-8', errors='replace')
                if any(message in contents for message in ('Malformed string', 'Numeric expression missing', 'Syntax error')):
                    status('setup_failed', workerPid=target.pid)
                    return
                if '\nSFX_DEBUGGER_READY\n' in contents.replace('\r', ''):
                    status('armed', desktopPid=owner.pid, workerPid=target.pid, debuggerPid=debugger.pid)
                if re.search(r'\n[0-9a-f]+:[0-9a-f]+>\s*$', contents):
                    debugger.stdin.write(b'.lastevent; ~* kp 30; bc *; qd\n')
                    debugger.stdin.flush()
                    debugger.wait(timeout=20)
                    status('unexpected_debugger_stop_detached', workerPid=target.pid)
                    return
                if debugger.poll() is not None:
                    log.close()
                    attached = None
                    if dump.exists() and dump.stat().st_size > 0:
                        status('captured', workerPid=target.pid, dump=str(dump))
                        return
                    status('debugger_finished_without_dump', workerPid=target.pid, exitCode=debugger.returncode)
                    return
            time.sleep(0.5)
    finally:
        if attached is not None:
            debugger, log, dump, target = attached
            try:
                detach(debugger, target)
            finally:
                log.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--cdb', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--desktop', type=Path, default=Path('F:/SFX-Desk-Personal/app-library-controls-v31/SFX Desk Personal.exe'))
    arguments = parser.parse_args()
    monitor(arguments.cdb.resolve(strict=True), arguments.output.resolve(), arguments.desktop.resolve(strict=True))

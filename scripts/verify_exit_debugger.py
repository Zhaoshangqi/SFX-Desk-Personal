import json
from pathlib import Path
import psutil
import struct
import subprocess
import time
import uuid

from exit_debugger import attach, detach

project = Path(__file__).resolve().parent.parent
cdb = project / '.cache/exit-debugger/tools/amd64/cdb.exe'
output = project / '.cache' / ('exit-breakpoint-qa-' + uuid.uuid4().hex[:8])
output.mkdir()
fixture = '''
import ctypes, sys, threading
threading.Thread(target=lambda: threading.Event().wait(120), daemon=True).start()
sys.stdin.readline()
if sys.argv[1] == 'exit':
    ctypes.WinDLL('kernel32').ExitProcess(0)
elif sys.argv[1] == 'terminate':
    operation=ctypes.WinDLL('ntdll').NtTerminateProcess
    operation.argtypes=[ctypes.c_void_p,ctypes.c_long]
    operation(ctypes.c_void_p(-1),7)
else:
    print('still-alive', flush=True)
    sys.stdin.readline()
'''
report = {'passed': False, 'runs': []}
for mode in ('exit', 'terminate', 'detach'):
    directory = output / mode
    directory.mkdir()
    (directory / 'symbols').mkdir()
    child = subprocess.Popen(['E:/Python/python.exe', '-u', '-c', fixture, mode], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    target = psutil.Process(child.pid)
    debugger, log, dump = attach(cdb, target, directory)
    try:
        deadline = time.monotonic() + 40
        log_path = directory / f'cdb-{child.pid}.log'
        while '\nSFX_DEBUGGER_READY\n' not in log_path.read_text(encoding='utf-8', errors='replace').replace('\r', ''):
            if debugger.poll() is not None or time.monotonic() > deadline:
                raise AssertionError(log_path.read_text(encoding='utf-8', errors='replace'))
            time.sleep(.1)
        if mode == 'detach':
            detach(debugger, target)
            assert child.poll() is None
            child.stdin.write(b'continue\n')
            child.stdin.flush()
            assert child.stdout.readline().strip() == b'still-alive'
            child.stdin.write(b'finish\n')
            child.stdin.flush()
            assert child.wait(timeout=15) == 0
            assert not dump.exists()
            report['runs'].append({'mode': mode, 'targetSurvivedDetach': True})
        else:
            child.stdin.write(b'exit\n')
            child.stdin.flush()
            assert child.wait(timeout=30) == (0 if mode == 'exit' else 7)
            debugger.wait(timeout=30)
            binary = dump.read_bytes()
            assert binary[:4] == b'MDMP'
            count, location = struct.unpack_from('<II', binary, 8)
            streams = {struct.unpack_from('<III', binary, location + position * 12)[0]: struct.unpack_from('<III', binary, location + position * 12)[1:] for position in range(count)}
            threads = struct.unpack_from('<I', binary, streams[3][1])[0]
            assert threads >= 2
            assert 9 not in streams
            assert '\nSFX_EXIT_INTERCEPT\n' in log_path.read_text(encoding='utf-8', errors='replace').replace('\r', '')
            report['runs'].append({'mode': mode, 'threadCount': threads, 'dumpBytes': len(binary), 'originalExitCodePreserved': True})
    finally:
        if debugger.poll() is None:
            detach(debugger, target)
        log.close()
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
report['passed'] = True
(output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report, indent=2))
print('REPORT=' + str(output / 'report.json'))

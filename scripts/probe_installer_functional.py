import json
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from verify_clean_portable import launch_and_test

project = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument('--no-debugger', action='store_true')
arguments = parser.parse_args()
installed = project.parent / 'SFX-Installer-QA-f0d687fac55b'
assert installed.parent == project.parent and installed.name.startswith('SFX-Installer-QA-')
output = project / '.cache' / ('installer-functional-probe-' + uuid.uuid4().hex[:8])
output.mkdir()
if (installed / 'data').exists():
    shutil.move(str(installed / 'data'), output / 'previous-test-data')
diagnostic = output / 'debug'
monitor = None if arguments.no_debugger else subprocess.Popen([str(project / '.venv/Scripts/python.exe'), str(project / 'scripts/exit_debugger.py'),
                            '--cdb', str(project / '.cache/exit-debugger/tools/amd64/cdb.exe'),
                            '--desktop', str(installed / 'SFX Desk Personal.exe'), '--output', str(diagnostic)],
                           stdout=subprocess.DEVNULL, stderr=(output / 'monitor.stderr.log').open('wb'),
                           creationflags=subprocess.CREATE_NO_WINDOW)
report = {'passed': False}
try:
    report['run'] = launch_and_test(installed, output, 'clip-sequence', True, True, cpu_only=True)
    report['passed'] = True
finally:
    if diagnostic.exists():
        (diagnostic / 'stop').touch()
    if monitor is not None:
        monitor.wait(timeout=30)
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str(output / 'report.json'), flush=True)

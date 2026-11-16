import json
import os
from pathlib import Path
import subprocess
import time
import uuid

from verify_packaged_history import JsonlWorker


root = Path(__file__).resolve().parents[1]
output = root / '.cache' / ('boot-probe-' + uuid.uuid4().hex[:8])
output.mkdir()
package = root / 'portable-candidates/prepared-cold-20260923-v25/SFX Desk Personal'
data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='1', PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output))
started = time.perf_counter()
worker = JsonlWorker([str(package / 'resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(package / 'resources/models')], output, environment, 'probe')
try:
    request = worker.send('health')
    for index in range(4):
        time.sleep(1)
        snapshot = subprocess.run([str(root / '.cache/diagnostics/python-tools/bin/py-spy.exe'), 'dump', '--pid', str(worker.process.pid)], capture_output=True, timeout=10)
        (output / f'{index}.txt').write_bytes(snapshot.stdout + snapshot.stderr)
    health = worker.receive(request, timeout=60)
    (output / 'result.json').write_text(json.dumps(dict(elapsedMs=(time.perf_counter()-started)*1000, health=health)))
    worker.eof()
finally:
    worker.cleanup()
print(output, flush=True)

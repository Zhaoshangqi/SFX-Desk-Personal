import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid

from verify_packaged_history import JsonlWorker

project = Path(__file__).resolve().parent.parent
installed = project.parent / 'SFX-Installer-QA-f0d687fac55b'
output = project / '.cache' / ('installed-clip-probe-' + uuid.uuid4().hex[:8])
output.mkdir()
data = output / 'data'
data.mkdir()
source = sqlite3.connect((installed / 'data/app.sqlite3').as_uri() + '?mode=ro', uri=True)
destination = sqlite3.connect(data / 'app.sqlite3')
source.backup(destination)
destination.execute('DELETE FROM vector_rows')
destination.execute('DELETE FROM vector_generations')
destination.commit()
destination.close()
source.close()
environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='1', PYTHONHOME='', PYTHONPATH='', CUDA_VISIBLE_DEVICES='-1',
                   SFX_MODEL_ROOT=str(installed / 'resources/models'), TEMP=str(output), TMP=str(output))
worker = JsonlWorker([str(installed / 'resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(installed / 'resources/models')], output, environment, 'clip')
report = {'passed': False, 'results': []}
try:
    worker.request('health', timeout=60)
    with sqlite3.connect(data / 'app.sqlite3') as connection:
        identifier = connection.execute("SELECT id FROM audio_files WHERE path LIKE '%portable-stereo.wav'").fetchone()[0]
    for repetition in range(10):
        preview = worker.request('preview', {'file_id': identifier}, timeout=60)
        region = worker.request('preview', {'file_id': identifier, 'phase': 'region', 'start': .2, 'end': 1.5, 'source_identity': preview['sourceIdentity']}, timeout=60)
        clip = worker.request('prepare_clip', {'file_id': identifier, 'start': .2, 'end': 1.5, 'source_identity': preview['sourceIdentity']}, timeout=60)
        report['results'].append({'repetition': repetition, 'clip': clip['path']})
    worker.eof()
    report['passed'] = True
finally:
    worker.cleanup()
    report['worker'] = worker.record
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)
    print('REPORT=' + str(output / 'report.json'), flush=True)

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid

from verify_packaged_history import JsonlWorker
from verify_network_package import check_formal_idle, scan

project = Path(__file__).resolve().parent.parent
package = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
formal_database = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
progress_file = Path('F:/SFX-Desk-Personal/data/index-progress/3ff4fd0fa6c46a7f27793d3f8d357d7bacb836ea79458c38a4c0b77e26e3f183.json')
check_formal_idle()
progress = json.loads(progress_file.read_text(encoding='utf-8'))
source = Path(progress['currentPath'])
output = project / '.cache' / ('stop-probe-' + uuid.uuid4().hex[:8])
output.mkdir()

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

before = digest(formal_database)
data = output / 'data'
shutil.copytree(project / '.cache/stop-file-probe-6b535c1c/network-corrected/data', data)
with sqlite3.connect(data / 'app.sqlite3') as connection:
    connection.execute('DELETE FROM vector_rows')
    connection.execute('DELETE FROM vector_generations')
    identifier = connection.execute('SELECT id FROM audio_files LIMIT 1').fetchone()[0]
    connection.execute('UPDATE audio_files SET path=? WHERE id=?', (str(source), identifier))
environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='1', PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output))
worker = JsonlWorker([str(package / 'resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(package / 'resources/models')], output, environment, 'last-network-file')
report = {'source': str(source), 'productionDataTouched': False, 'runs': [], 'passed': False}
try:
    worker.request('health', timeout=60)
    for repetition in range(2):
        started = time.perf_counter()
        result = worker.request('classify', {'file_id': identifier}, timeout=120)
        report['runs'].append({'seconds': time.perf_counter() - started, 'classified': bool(result)})
    worker.eof()
finally:
    worker.cleanup()
    report['worker'] = worker.record
    report['formalDatabaseUnchanged'] = digest(formal_database) == before
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

library = output / 'nearby-files'
library.mkdir()
nearby = sorted(source.parent.glob('*.wav'))
position = nearby.index(source)
selected = nearby[max(0, position - 4):position + 4]
copied = []
for candidate in selected:
    destination = library / candidate.name
    shutil.copy2(candidate, destination)
    assert digest(candidate) == digest(destination)
    copied.append(str(candidate))
report['copiedSourceFiles'] = copied
report['ingestionRuns'] = []
for repetition in range(2):
    result, snapshot = scan(package, library, output / f'ingestion-{repetition}', len(selected), shared_model_root=package / 'resources/models', timeout_seconds=240)
    report['ingestionRuns'].append({key: value for key, value in result.items() if key != 'samples'})
report['formalDatabaseUnchanged'] = digest(formal_database) == before
report['passed'] = report['formalDatabaseUnchanged'] and worker.record['exitCode'] == 0
(output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=2))
print('REPORT=' + str(output / 'report.json'))

import hashlib
import json
import os
import queue
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

import numpy as np


def main():
    production = Path('F:/SFX-Desk-Personal')
    resources = production / 'app-library-controls-v31/resources'
    output = Path('F:/SFX-Scan-Isolated-QA') / ('packaged-ab-' + str(time.time_ns()))
    output.mkdir(parents=True)
    with sqlite3.connect((production / 'data/app.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
        candidates = connection.execute('SELECT parent_path,count(*) FROM audio_files GROUP BY parent_path HAVING count(*) BETWEEN 10 AND 24 LIMIT 60').fetchall()
    source = None
    for name, count in candidates:
        directory = Path(name)
        if directory.is_dir():
            files = list(directory.iterdir())
            if not any(path.is_dir() for path in files) and sum(path.suffix.lower() == '.wav' for path in files) == count:
                source = directory
                break
    assert source is not None
    before = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in source.iterdir() if path.is_file()}
    report = {'source': str(source), 'sample_files': len(before), 'scope': 'Packaged workers; real full directory enumeration and scan, then facets and browse RPC; excludes actual frontend paint; OS cache not flushed', 'runs': []}
    print('SOURCE=' + str(source), flush=True)
    expected = None
    for position, variant in enumerate(['old', 'new', 'new', 'old']):
        worker = resources / ('worker-backup-20260929-101514' if variant == 'old' else 'worker')
        root = output / str(position)
        root.mkdir()
        data = root / 'data'
        data.mkdir()
        with sqlite3.connect(data / 'app.sqlite3') as connection:
            for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
                connection.executescript((worker / '_internal/sfx_model_kit' / name).read_text(encoding='utf-8'))
        messages = queue.Queue()
        environment = dict(os.environ, PYTHONPATH='', PYTHONHOME='', SFX_DISABLE_SEARCH_WARMUP='1')
        with (root / 'worker.log').open('w', encoding='utf-8') as log:
            started = time.perf_counter()
            process = subprocess.Popen([str(worker / 'sfx-worker.exe'), '--data', str(data), '--models', str(resources / 'models')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf-8', env=environment, creationflags=subprocess.CREATE_NO_WINDOW)

            def reader():
                for line in process.stdout:
                    messages.put(json.loads(line))

            thread = threading.Thread(target=reader)
            thread.start()

            def request(method, params=None):
                process.stdin.write(json.dumps(dict(version=1, id=method, method=method, params=params or {})) + '\n')
                process.stdin.flush()
                response = messages.get(timeout=180)
                assert response.get('id') == method and not response.get('error'), response
                return response['result']

            try:
                request('health')
                startup = time.perf_counter() - started
                scans = []
                for mode in ('first', 'unchanged'):
                    stages = {}
                    started = time.perf_counter()
                    job = request('start_scan', {'root': str(source)})
                    deadline = time.monotonic() + 240
                    previous = time.perf_counter()
                    while True:
                        status = next(item for item in request('jobs') if item['id'] == job['jobId'])
                        stamp = time.perf_counter()
                        stage = status.get('progress', {}).get('stage', status['state'])
                        stages[stage] = stages.get(stage, 0) + stamp - previous
                        previous = stamp
                        if status['state'] in ('completed', 'failed', 'paused') and stage == status['state']:
                            break
                        assert time.monotonic() < deadline, status
                        time.sleep(.1)
                    completed = time.perf_counter() - started
                    assert status['state'] == 'completed', status
                    request('facets')
                    results = request('search', {'query': '', 'mode': 'keyword'})
                    scans.append(dict(mode=mode, completed_seconds=completed, including_catalog_seconds=time.perf_counter()-started, total=results['total'], progress=status['progress'], sampled_stages=stages))
                with sqlite3.connect(data / 'app.sqlite3') as connection:
                    rows = connection.execute('SELECT a.path,d.description,d.keywords,d.ucs_catid,d.ucs_confidence,g.matrix_path,v.row_index FROM audio_files a JOIN audio_details d ON d.file_id=a.id JOIN vector_rows v ON v.file_id=a.id JOIN vector_generations g ON g.id=v.generation_id ORDER BY a.path').fetchall()
                evidence = []
                for row in rows:
                    with Path(row[5]).open('rb') as stream:
                        stream.seek(row[6] * 512 * 4)
                        vector = stream.read(512 * 4)
                    evidence.append((row[:5], hashlib.sha256(vector).hexdigest()))
                if expected is None:
                    expected = evidence
                assert evidence == expected
                result = dict(variant=variant, startup_seconds=startup, scans=scans, exact_match=True)
                report['runs'].append(result)
                print(json.dumps({'variant': variant, 'startup': startup, 'scans': [{key: item[key] for key in ('mode','including_catalog_seconds','total')} for item in scans]}), flush=True)
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise RuntimeError('Owned benchmark worker did not exit normally')
                thread.join(timeout=3)
                assert process.returncode == 0
            (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert before == {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in source.iterdir() if path.is_file()}
    print('REPORT=' + str(output / 'result.json'), flush=True)


if __name__ == '__main__':
    main()

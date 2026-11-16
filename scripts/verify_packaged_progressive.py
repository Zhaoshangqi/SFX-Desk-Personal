import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
import time
import uuid

import numpy as np

from sfx_model_kit.desktop_store import SPACE, connect, initialize
from verify_packaged_history import JsonlWorker, require


def verify(portable):
    project = Path(__file__).resolve().parents[1]
    portable = portable.resolve()
    require(portable.is_relative_to(project / 'portable-candidates'), 'Only isolated candidate packages')
    directory = project / '.cache' / ('progressive-package-qa-' + uuid.uuid4().hex[:10])
    data, models = directory / 'data', directory / 'empty-models'
    data.mkdir(parents=True)
    models.mkdir()
    database = data / 'app.sqlite3'
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript((project / 'src/sfx_model_kit/desktop_initial_schema.sql').read_text(encoding='utf8'))
    initialize(database)
    vectors = np.random.default_rng(31).normal(size=(10000, 512)).astype('<f4')
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    matrix = data / 'vectors.bin'
    vectors.tofile(matrix)
    with connect(database) as connection:
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('qa','QA',?,'now','now')", (str(directory / 'synthetic'),))
        connection.executemany("INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,'qa',?,?,?,'wav',?,100,1,'now')",
            [(identifier, str(directory / 'synthetic' / f'tone-{identifier}.wav'), f'tone-{identifier}.wav', f'tone-{identifier}', str(directory / 'synthetic')) for identifier in range(1, 10001)])
        connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,created_at) VALUES('qa','qa',?,512,'active',10000,?,'now')", (SPACE, str(matrix)))
        connection.executemany("INSERT INTO vector_rows VALUES('qa',?,?)", [(position, position + 1) for position in range(10000)])
    executable = portable / 'resources/worker/sfx-worker.exe'
    environment = dict(os.environ, PYTHONPATH='', PYTHONHOME='', TEMP=str(directory), TMP=str(directory), SFX_DISABLE_SEARCH_WARMUP='0')
    worker = JsonlWorker([str(executable), '--data', str(data), '--models', str(models)], directory, environment, 'progressive')
    report = dict(passed=False, boundary='Owned packaged worker with synthetic 10000-row catalog; real native ANN build and large focused policy path, no source audio/models/UI.', workerSha256=hashlib.sha256(executable.read_bytes()).hexdigest())
    try:
        initial = worker.request('health', timeout=60)
        require(initial['annPreview']['state'] == 'idle', 'Unused ANN worker must remain idle on startup')
        first = worker.request('search', dict(mode='audio', reference_id=1, limit=200,
                               retrieval_policy={'version': 1, 'mode': 'focused'}), timeout=30)
        require(first['totalIsExact'] and not first['approximate'], 'Default focused path must remain complete')
        require(worker.request('health')['annPreview']['state'] == 'idle', 'Focused search started an unused ANN worker')
        legacy = worker.request('search', dict(mode='audio', reference_id=1, limit=200, progress_id='legacy-start'), timeout=30)
        require(legacy['totalIsExact'] and legacy['total'] == 9999, 'Lazy preview startup changed full results')
        report['lazyAnnStartup'] = True
        started = time.monotonic()
        deadline = started + 90
        while True:
            health = worker.request('health', timeout=60)
            require(health['capabilities']['progressiveSearch'] == 1, 'Missing progressive capability')
            state = health['annPreview']['state']
            require(state != 'unavailable', str(health['annPreview']))
            if state == 'ready':
                break
            require(time.monotonic() < deadline, 'ANN did not become ready')
            time.sleep(.1)
        require(list((data / 'cache/ann-preview-v1').glob('*/*')), 'No sealed native artifact')
        report['readySeconds'] = time.monotonic() - started
        report['annPreview'] = health['annPreview']
        exact = worker.request('search', dict(mode='audio', reference_id=1, limit=200), timeout=30)
        progressive = worker.request('search', dict(mode='audio', reference_id=1, limit=200, progress_id='package-preview'), timeout=30)
        require(not exact['warning'] and not progressive['warning'], 'Unexpected semantic fallback')
        require(exact['results'] == progressive['results'] and exact['total'] == progressive['total'] == 9999, 'Exact results changed')
        status = worker.request('search_progress', dict(progress_id='package-preview'))
        require(status['state'] == 'complete' and status['revision'] >= 3 and not status['results'], 'ANN and finalizing preview were not both published and retired')
        require(progressive['totalIsExact'], 'Final result must remain exact')
        report.update(progress=status, exactTotal=exact['total'], exactFirstPageParity=True)
        focused = worker.request('search', dict(mode='audio', reference_id=1, limit=200,
                                retrieval_policy={'version': 1, 'mode': 'focused'}), timeout=30)
        require(focused['total'] <= 2000 and focused['retrieval']['resultLimit'] == 2000, 'Focused contract missing')
        report['focusedTotal'] = focused['total']
        report['focusedLimit'] = focused['retrieval']['resultLimit']
        report['fastAttempts'] = []
        for attempt in range(5):
            fast = worker.request('search', dict(mode='audio', reference_id=1, limit=200,
                                 retrieval_policy={'version': 1, 'mode': 'fast'}), timeout=30)
            report['fastExecution'] = fast.get('searchExecution')
            report['fastApproximate'] = fast.get('approximate')
            report['fastAttempts'].append(dict(execution=fast.get('searchExecution'), approximate=fast.get('approximate')))
            if fast.get('approximate'):
                break
            require(fast.get('searchExecution', {}).get('fallbackReason') == 'index_unavailable', 'Unexpected fast failure')
            require(fast['totalIsExact'] and fast['results'] == focused['results'] and fast['total'] == focused['total'], 'Complete fallback differs from focused search')
            time.sleep(.2)
        require(fast['approximate'] and not fast['totalIsExact'], 'Fast candidate counts must not claim completeness')
        require(fast['searchExecution']['backend'] == 'approximate', 'Packaged ANN path not used')
        require(fast['total'] <= 2000 and fast['retrieval']['algorithm'] == 'clap-fast-v1', 'Fast policy missing')
        report['fastExecution'] = fast['searchExecution']
        report['fastTotal'] = fast['total']
        worker.eof()
        report['passed'] = True
    finally:
        worker.cleanup()
        report['process'] = worker.record
        report['passed'] = report['passed'] and worker.record['exitCode'] == 0
        path = directory / 'report.json'
        path.write_text(json.dumps(report, indent=2), encoding='utf8')
        print(path, flush=True)
    require(report['passed'], 'Packaged progressive verification failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('portable', type=Path)
    verify(parser.parse_args().portable)

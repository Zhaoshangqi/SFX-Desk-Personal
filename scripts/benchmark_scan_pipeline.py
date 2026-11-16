import json
import argparse
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.desktop_store import connect, verify_models
from sfx_model_kit.index_progress import IndexProgress


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models-only', action='store_true')
    options = parser.parse_args()
    output = Path('F:/SFX-Scan-Isolated-QA') / ('pipeline-' + str(time.time_ns()))
    output.mkdir(parents=True)
    sample = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    paths = [Path(item['path']) for item in sample['files']]
    groups = {}
    for path in paths:
        groups.setdefault(str(path.parent), []).append(path.name)
    model_root = Path('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models')
    started = time.perf_counter()
    hashes = verify_models(model_root)
    report = {'scope': '10 selected original network audio files, index DB on F as production; real metadata/decode/CUDA/UCS/vector save/finalization; injected fixed discovery listing, no full-tree discovery/UI/process startup; OS cache not flushed', 'model_verification_seconds': time.perf_counter() - started, 'runs': []}
    template = output / 'template.sqlite3'
    with sqlite3.connect(template) as connection:
        package = Path(indexer.__file__).parent
        connection.executescript((package / 'desktop_initial_schema.sql').read_text())
        connection.executescript((package / 'desktop_schema.sql').read_text())
    cached = None
    expected = None
    modes = ['serial_fresh', 'prefetch_first', 'prefetch_reused', 'serial_fresh', 'prefetch_reused']
    if options.models_only:
        modes = ['prefetch_first', 'prefetch_reused', 'prefetch_first', 'prefetch_reused', 'prefetch_reused', 'prefetch_first']
    for position, mode in enumerate(modes):
        root = output / str(position)
        root.mkdir()
        database = root / 'app.sqlite3'
        shutil.copyfile(template, database)
        service = SimpleNamespace(database=database, data_root=root, model_root=model_root, model_hashes=hashes, _model_lock=threading.RLock())
        manager = indexer.IndexManager(service)
        if mode == 'prefetch_reused':
            manager._scan_model_key, manager._scan_runtime, manager._scan_ucs = cached
        with connect(database) as connection:
            connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(root),))
            connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
        manager.progress = IndexProgress(root, 'job')
        original_prefetch = indexer.ClapRuntime.start_audio_prefetch
        if mode == 'serial_fresh':
            indexer.ClapRuntime.start_audio_prefetch = lambda runtime, paths: None
        started = time.perf_counter()
        try:
            with patch.object(indexer.os, 'walk', lambda *args, **kwargs: ((parent, [], names) for parent, names in groups.items())):
                manager._run('job', 'test', root)
        finally:
            elapsed = time.perf_counter() - started
            indexer.ClapRuntime.start_audio_prefetch = original_prefetch
        status = manager.status()[0]
        assert status['state'] == 'completed', status
        assert status['progress']['vectors']['written'] == 10, status
        assert status['progress']['ucs']['written'] == 10, status
        with connect(database) as connection:
            generation = connection.execute('SELECT matrix_path FROM vector_generations').fetchone()[0]
            classifications = [tuple(row) for row in connection.execute('SELECT file_id,ucs_catid,ucs_confidence,description,keywords FROM audio_details ORDER BY file_id')]
        vectors = np.fromfile(generation, dtype='<f4')
        if expected is None:
            expected = vectors, classifications
        assert np.array_equal(expected[0], vectors)
        assert expected[1] == classifications
        if mode.startswith('prefetch'):
            cached = manager._scan_model_key, manager._scan_runtime, manager._scan_ucs
        result = {'mode': mode, 'seconds': elapsed, 'providers': manager._scan_runtime.audio_session.get_providers(), 'vectors_and_metadata_exact_match': True}
        report['runs'].append(result)
        print(json.dumps(result), flush=True)
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        if mode == 'serial_fresh':
            manager._scan_runtime = manager._scan_ucs = None
    print('REPORT=' + str(output / 'result.json'), flush=True)


if __name__ == '__main__':
    main()

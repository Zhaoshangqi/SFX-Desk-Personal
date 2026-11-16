import gc
import json
from pathlib import Path
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf

from benchmark_window_ingestion import snapshot
from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.desktop_store import connect, verify_models
from sfx_model_kit.index_progress import IndexProgress


def main():
    root = Path('.cache') / ('short-groups-mixed-' + str(time.time_ns()))
    source = root / 'audio'
    source.mkdir(parents=True)
    for position, duration in enumerate([.3, .8, 1, 3, 5, 8, 9, 10, 12, 21]):
        rate = 44100 if position % 2 else 48000
        timeline = np.arange(round(rate * duration), dtype=np.float32) / rate
        sf.write(source / f'{position}.wav', .1 * np.sin(2 * np.pi * (440 + position * 50) * timeline), rate)
    (source / 'bad.wav').write_bytes(b'RIFFbad')
    signatures = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in source.iterdir()}
    models = Path('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models')
    hashes = verify_models(models)
    original = indexer.ClapRuntime
    expected = None
    report = {'passed': False, 'runs': []}
    for enabled in (False, True):
        data = root / str(enabled)
        data.mkdir()
        database = data / 'app.sqlite3'
        with sqlite3.connect(database) as connection:
            for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
                connection.executescript((Path(indexer.__file__).parent / name).read_text(encoding='utf-8'))
        manager = indexer.IndexManager(SimpleNamespace(database=database, data_root=data, model_root=models,
                                      model_hashes=hashes, _model_lock=threading.RLock()))
        with connect(database) as connection:
            connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(source.resolve()),))
            connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
        manager.progress = IndexProgress(data, 'job')
        def factory(*args, **kwargs):
            runtime = original(*args, **kwargs)
            runtime.scan_short_groups = enabled
            return runtime
        with patch.object(indexer, 'ClapRuntime', factory):
            manager._run('job', 'test', source.resolve())
        status = manager.status()[0]
        assert status['state'] == 'completed', status
        assert status['progress']['vectors']['written'] == 10, status
        assert status['progress']['vectors']['failed'] == 1, status
        current = snapshot(database)
        if expected is None:
            expected = current
        assert current[:2] == expected[:2]
        np.testing.assert_array_equal(current[2], expected[2])
        report['runs'].append({'grouped': enabled, 'status': status, 'exactParity': True})
        manager._scan_runtime = manager._scan_ucs = None
        del manager
        gc.collect()
    assert signatures == {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in source.iterdir()}
    report['passed'] = True
    (root / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('REPORT=' + str((root / 'report.json').resolve()))


if __name__ == '__main__':
    main()

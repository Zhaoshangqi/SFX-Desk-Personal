import argparse
import json
from pathlib import Path
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.index_progress import IndexProgress


class SerialPreparation:
    def __init__(self, paths, prepare, check_cancel, **kwargs):
        self.paths = paths
        self.prepare = prepare
        self.check_cancel = check_cancel

    def __iter__(self):
        for path in self.paths:
            yield path, SimpleNamespace(result=lambda path=path: self.prepare(path, self.check_cancel))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def snapshot(database):
    with connect(database) as connection:
        rows = connection.execute('SELECT a.id,a.path,a.size_bytes,a.modified_ns,a.available,d.duration_ms,d.sample_rate,d.channels,d.description,d.keywords,d.vendor,d.collection,d.metadata_json,c.state,c.version,c.last_error_code FROM audio_files a JOIN audio_details d ON d.file_id=a.id JOIN component_state c ON c.audio_file_id=a.id AND c.component=\'metadata\' ORDER BY a.id')
        return [list(row) for row in rows]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--workers', default='1,4,4,1,1,4')
    options = parser.parse_args()
    modes = [int(value) for value in options.workers.split(',')]
    assert modes and all(1 <= value <= 16 for value in modes)
    source = options.source.resolve(strict=True)
    assert source.is_dir()
    files = sorted(path for path in source.rglob('*') if path.is_file() and path.suffix.lower() in indexer.EXTENSIONS)
    assert 1 <= len(files) <= 1000
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    root = Path(__file__).resolve().parents[1] / '.cache' / ('metadata-benchmark-' + str(time.time_ns()))
    root.mkdir()
    report = {'scope': 'Actual directory discovery, metadata extraction, technical probes and SQLite persistence; no vectors, GPU, UCS inference or UI; fresh isolated database per run; OS cache not flushed', 'source': str(source), 'files': len(files), 'runs': []}
    expected = None
    parallel = indexer.MetadataPrefetch
    for position, workers in enumerate(modes):
        data = root / str(position)
        data.mkdir()
        database = data / 'app.sqlite3'
        with sqlite3.connect(database) as connection:
            for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
                connection.executescript((Path(indexer.__file__).parent / name).read_text(encoding='utf-8'))
        service = SimpleNamespace(database=database, data_root=data, model_root=root / 'unused', model_hashes={}, _model_lock=threading.RLock())
        manager = indexer.IndexManager(service)
        with connect(database) as connection:
            connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(source),))
            connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
        manager.progress = IndexProgress(data, 'job')
        with patch.object(indexer, 'MetadataPrefetch', SerialPreparation if workers == 1 else parallel), patch.object(indexer, 'metadata_workers', lambda paths: workers):
            stamp = time.perf_counter()
            manager._discover('job', 'test', source)
            seconds = time.perf_counter() - stamp
            actual = snapshot(database)
            if expected is None:
                expected = actual
            assert actual == expected, 'Ordered metadata or file identity differs'
            fresh = dict(manager.progress.value['metadata'])
            assert fresh['processed'] == len(files)
            manager.progress = IndexProgress(data, 'job')
            stamp = time.perf_counter()
            manager._discover('job', 'test', source)
            repeated_seconds = time.perf_counter() - stamp
            assert snapshot(database) == expected
            run = {'workers': workers, 'seconds': seconds, 'rescan_seconds': repeated_seconds, 'metadata': fresh, 'rescan_metadata': dict(manager.progress.value['metadata']), 'exact_parity': True}
            report['runs'].append(run)
            print(json.dumps(run), flush=True)
    assert signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report['source_signatures_unchanged'] = True
    output = root / 'report.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(output)}), flush=True)


if __name__ == '__main__':
    main()

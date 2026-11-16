import json
import argparse
import shutil
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

from sfx_model_kit import desktop_indexer as indexer, scan_metadata
from sfx_model_kit.desktop_store import connect, now
from sfx_model_kit.index_progress import IndexProgress


def previous_batch(manager, paths):
    for path in paths:
        manager._yield_to_search('job')
        manager.progress.stage('metadata', path)
        prepared = scan_metadata.prepare_file(manager.service.database, 'test', path, indexer.read_metadata, lambda: manager._check_signal('job'))
        manager._yield_to_search('job')
        assert not prepared['error']
        with connect(manager.service.database) as connection:
            assert scan_metadata.persist_file(connection, 'test', prepared) is not None
        extraction = prepared['extraction']
        counts = manager.progress.value['metadata']
        counts['processed'] += 1
        counts[extraction['state']] += 1
        counts['reused'] += int(prepared['reused'])
        for field in ('description', 'keywords'):
            counts[field] += int(bool(extraction.get('fields', {}).get(field)))
        manager.progress.committed()
    with connect(manager.service.database) as connection:
        count = connection.execute("SELECT count(*) FROM audio_files WHERE library_id='test'").fetchone()[0]
        connection.execute("UPDATE libraries SET file_count=?,updated_at=? WHERE id='test'", (count, now()))
        connection.execute("UPDATE ai_jobs SET total=?,current_path=?,updated_at=? WHERE library_id='test' AND state='scanning'", (count, str(paths[-1]), now()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--checkpoint-only', action='store_true')
    options = parser.parse_args()
    original = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    paths = [Path(item['path']) for item in original['files']]
    output = Path('.cache') / ('batch-write-benchmark-' + str(time.time_ns()))
    output.mkdir(parents=True)
    template = output / 'template.sqlite3'
    package = Path(scan_metadata.__file__).parent
    with sqlite3.connect(template) as connection:
        connection.executescript((package / 'desktop_initial_schema.sql').read_text())
        connection.executescript((package / 'desktop_schema.sql').read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(output),))
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
    report = {'scope': 'Actual metadata scan batch, state checks and progress persistence; excludes decoding, vectors, UCS, full discovery, startup and UI; OS cache not flushed', 'files': original['files'], 'runs': []}
    report['checkpoint_only'] = options.checkpoint_only
    expected = None
    before = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    for position, mode in enumerate(['previous', 'optimized', 'optimized', 'previous', 'previous', 'optimized']):
        root = output / str(position)
        root.mkdir()
        database = root / 'app.sqlite3'
        shutil.copyfile(template, database)
        manager = indexer.IndexManager(SimpleNamespace(database=database, data_root=root))
        with connect(database) as connection:
            connection.execute("UPDATE ai_jobs SET state='scanning' WHERE id='job'")
        manager.blocked_paths = set()
        manager.progress = IndexProgress(root, 'job')
        if options.checkpoint_only and mode == 'previous':
            manager._background_check = manager._check
        started = time.perf_counter()
        if mode == 'previous' and not options.checkpoint_only:
            previous_batch(manager, paths)
        else:
            manager._scan_batch('test', paths, 'job')
        manager.progress.save(force=True)
        elapsed = time.perf_counter() - started
        with connect(database) as connection:
            rows = [tuple(row) for row in connection.execute('SELECT a.path,a.size_bytes,a.modified_ns,d.duration_ms,d.sample_rate,d.channels,d.description,d.keywords,d.metadata_json FROM audio_files a JOIN audio_details d ON a.id=d.file_id ORDER BY a.path')]
        if expected is None:
            expected = rows
        assert expected == rows and len(rows) == 10
        assert manager.progress.value['metadata']['failed'] == 0
        report['runs'].append({'mode': mode, 'seconds': elapsed})
        print(json.dumps(report['runs'][-1]), flush=True)
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert before == [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    report['metadata_exact_match'] = True
    report['source_stat_unchanged'] = True
    (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str((output / 'result.json').resolve()), flush=True)


if __name__ == '__main__':
    main()

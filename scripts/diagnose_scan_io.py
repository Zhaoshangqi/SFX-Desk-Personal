import hashlib
import json
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from sfx_model_kit import desktop_indexer as indexer, scan_metadata, index_progress
from sfx_model_kit.desktop_store import connect


def main():
    token = str(time.time_ns())
    output = Path('.cache') / ('scan-io-' + token)
    local = Path('F:/SFX-Scan-Isolated-QA') / token
    output.mkdir(parents=True)
    local.mkdir(parents=True)
    prior = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    original = [Path(item['path']) for item in prior['files']]
    copied = []
    for position, path in enumerate(original):
        destination = local / 'audio' / str(position) / path.name
        destination.parent.mkdir(parents=True)
        shutil.copyfile(path, destination)
        with path.open('rb') as source, destination.open('rb') as target:
            assert hashlib.file_digest(source, 'sha256').digest() == hashlib.file_digest(target, 'sha256').digest()
        copied.append(destination)
    template = local / 'template.sqlite3'
    package = Path(scan_metadata.__file__).parent
    with sqlite3.connect(template) as connection:
        connection.executescript((package / 'desktop_initial_schema.sql').read_text())
        connection.executescript((package / 'desktop_schema.sql').read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'scanning','now','now')", (str(local),))
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','test','scanning','now')")
    report = {'scope': '10 real files, warm filesystem cache after verified copy; metadata stage only, no vectors/decode/UI; isolated databases', 'runs': [], 'local_test_root': str(local)}
    original_prepare = indexer.prepare_file
    original_save = index_progress.IndexProgress.save
    metrics = {}

    @contextmanager
    def measured_connect(database):
        manager = connect(database)
        started = time.perf_counter()
        connection = manager.__enter__()
        metrics['db_open'] += time.perf_counter() - started
        metrics['db_connections'] += 1
        try:
            yield connection
        except BaseException as error:
            manager.__exit__(type(error), error, error.__traceback__)
            raise
        else:
            started = time.perf_counter()
            manager.__exit__(None, None, None)
            metrics['db_commit_close'] += time.perf_counter() - started

    def prepare(*args, **kwargs):
        started = time.perf_counter()
        try:
            return original_prepare(*args, **kwargs)
        finally:
            metrics['metadata_read'] += time.perf_counter() - started

    def save(instance, *args, **kwargs):
        started = time.perf_counter()
        try:
            return original_save(instance, *args, **kwargs)
        finally:
            metrics['progress_save'] += time.perf_counter() - started

    expected = None
    for round_number in range(3):
        combinations = [('network', 'E'), ('local', 'F'), ('network', 'F'), ('local', 'E')]
        if round_number % 2:
            combinations.reverse()
        for source_name, drive in combinations:
            root = (output if drive == 'E' else local) / f'{round_number}-{source_name}-{drive}'
            root.mkdir()
            database = root / 'app.sqlite3'
            shutil.copyfile(template, database)
            manager = indexer.IndexManager(SimpleNamespace(database=database, data_root=root))
            with connect(database) as connection:
                connection.execute("UPDATE ai_jobs SET state='scanning' WHERE id='job'")
            manager.blocked_paths = set()
            manager.progress = index_progress.IndexProgress(root, 'job')
            metrics = dict(db_open=0., db_commit_close=0., db_connections=0, metadata_read=0., progress_save=0.)
            indexer.connect = scan_metadata.connect = measured_connect
            indexer.prepare_file = prepare
            index_progress.IndexProgress.save = save
            started = time.perf_counter()
            try:
                manager._scan_batch('test', original if source_name == 'network' else copied, 'job')
                manager.progress.save(force=True)
            finally:
                elapsed = time.perf_counter() - started
                indexer.connect = scan_metadata.connect = connect
                indexer.prepare_file = original_prepare
                index_progress.IndexProgress.save = original_save
            assert manager.progress.value['metadata']['processed'] == 10
            assert manager.progress.value['metadata']['failed'] == 0
            with connect(database) as connection:
                rows = [tuple(row) for row in connection.execute('SELECT a.file_name,d.duration_ms,d.sample_rate,d.channels,d.description,d.keywords FROM audio_files a JOIN audio_details d ON a.id=d.file_id ORDER BY a.file_name')]
            if expected is None:
                expected = rows
            assert rows == expected
            result = dict(round=round_number, source=source_name, database_drive=drive, total=elapsed, **metrics)
            report['runs'].append(result)
            print(json.dumps(result), flush=True)
            (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str((output / 'result.json').resolve()), flush=True)


if __name__ == '__main__':
    main()

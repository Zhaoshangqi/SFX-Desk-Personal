from contextlib import contextmanager

from sfx_model_kit import desktop_indexer as indexer, scan_metadata
from test_index_progress import fixture, run_scan
from test_index_progress_regressions import harness
from sfx_model_kit.desktop_store import connect


def test_ten_metadata_files_share_one_write_transaction(fixture, monkeypatch):
    service, source, calls = fixture
    for position in range(9):
        (source / f'copy-{position}.wav').write_bytes((source / 'tagged.wav').read_bytes())
    connections = []
    original = indexer.persist_file

    def persist(connection, *args):
        connections.append(connection)
        return original(connection, *args)

    monkeypatch.setattr(indexer, 'persist_file', persist)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert len(connections) == 10
    assert len({id(connection) for connection in connections}) == 1
    assert result['progress']['metadata']['processed'] == 10


def test_metadata_snapshot_does_not_open_per_file_connections(fixture, monkeypatch):
    service, source, calls = fixture
    run_scan(service, source)
    paths = [source / 'tagged.wav']
    snapshot = scan_metadata.load_metadata_snapshot(service.database, paths)

    @contextmanager
    def unexpected(*args):
        raise AssertionError('Per-file database lookup')
        yield

    monkeypatch.setattr(scan_metadata, 'connect', unexpected)
    result = scan_metadata.prepare_file(service.database, next(iter(snapshot.values()))[0]['library_id'], paths[0], indexer.read_metadata, lambda: None, existing_snapshot=snapshot[str(paths[0])])
    assert result['reused']


def test_cancel_commits_prepared_metadata_and_resume_reuses_it(harness, monkeypatch):
    original = indexer.prepare_file

    def interrupt_after_prepare(*args, **kwargs):
        result = original(*args, **kwargs)
        harness.manager.stop.set()
        return result

    monkeypatch.setattr(indexer, 'prepare_file', interrupt_after_prepare)
    result = harness.run('cancel-prepared')
    assert result['state'] == 'paused'
    assert result['progress']['metadata']['processed'] == 1
    with connect(harness.database) as connection:
        assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] == 1
        assert connection.execute('SELECT file_count FROM libraries').fetchone()[0] == 1
    monkeypatch.setattr(indexer, 'prepare_file', original)
    harness.manager.stop.clear()
    repeated = harness.run('resume-prepared')
    assert repeated['state'] == 'completed'
    assert repeated['progress']['metadata']['reused'] == 1


def test_metadata_transaction_failure_does_not_publish_partial_counts(harness, monkeypatch):
    import sqlite3
    original = indexer.persist_file

    def fail(connection, *args):
        original(connection, *args)
        raise sqlite3.OperationalError('commit failed')

    monkeypatch.setattr(indexer, 'persist_file', fail)
    result = harness.run('rollback')
    assert result['state'] == 'failed'
    assert result['progress']['metadata']['processed'] == 0
    with connect(harness.database) as connection:
        assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] == 0
        assert connection.execute('SELECT file_count FROM libraries').fetchone()[0] == 0


def test_many_batches_only_count_library_at_scan_boundaries(fixture, monkeypatch):
    service, source, calls = fixture
    for position in range(69):
        (source / f'count-{position}.wav').write_bytes((source / 'tagged.wav').read_bytes())
    statements = []
    original = indexer.connect

    @contextmanager
    def trace(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(indexer, 'connect', trace)
    for attempt in range(2):
        if attempt:
            with connect(service.database) as connection:
                connection.execute('UPDATE libraries SET file_count=9999')
        statements.clear()
        result = run_scan(service, source)
        assert result['state'] == 'completed'
        counts = [sql for sql in statements if sql.lower().startswith('select count(*) from audio_files where library_id=')]
        assert len(counts) <= 2
        with connect(service.database) as connection:
            assert connection.execute('SELECT file_count FROM libraries').fetchone()[0] == 70

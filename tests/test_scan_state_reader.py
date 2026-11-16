import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from test_index_cancel_signal import manager
from test_index_compaction import store
from test_vector_search_contract import catalog
from sfx_model_kit import desktop_indexer
from sfx_model_kit.desktop_store import connect


def instance(tmp_path):
    database = tmp_path / 'state.sqlite3'
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE ai_jobs(id TEXT PRIMARY KEY,state TEXT)')
        connection.execute("INSERT INTO ai_jobs VALUES('current','indexing')")
    result = manager()
    result.service = SimpleNamespace(database=database)
    return result, database


def test_reader_observes_external_state_and_does_not_pin_snapshot(tmp_path):
    result, database = instance(tmp_path)
    result._open_state_reader()
    try:
        assert result._active('current')
        assert not result._state_reader.in_transaction
        with sqlite3.connect(database) as connection:
            connection.execute("UPDATE ai_jobs SET state='paused'")
        assert not result._active('current')
        assert not result._state_reader.in_transaction
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            result._state_reader.execute("UPDATE ai_jobs SET state='indexing'")
    finally:
        result._close_state_reader()


def test_reader_is_reused_and_closed_explicitly(tmp_path):
    result, database = instance(tmp_path)
    result._open_state_reader()
    reader = result._state_reader
    statements = []
    reader.set_trace_callback(statements.append)
    for attempt in range(20):
        assert result._active('current')
        assert result._state_reader is reader
    assert len(statements) == 20 and all(statement.startswith('SELECT') for statement in statements)
    result._close_state_reader()
    assert result._state_reader is None
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        reader.execute('SELECT 1')
    result._close_state_reader()


def test_other_threads_use_the_original_connection_path(tmp_path):
    result, database = instance(tmp_path)
    result._open_state_reader()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            assert executor.submit(result._active, 'current').result(timeout=3)
    finally:
        result._close_state_reader()


@pytest.mark.parametrize('outcome', ['completed', 'paused', 'cancelled', 'failed'])
@pytest.mark.parametrize('reader_mode', ['default', '1', '0'])
def test_run_closes_reader_on_every_outcome(store, monkeypatch, outcome, reader_mode):
    database, root = store
    result = manager()
    result.service = SimpleNamespace(database=database, data_root=root)
    result.blocked_paths = set()
    result.progress = SimpleNamespace(stage=lambda *args, **kwargs: None, error=lambda *args: None, value={'stage': 'scan'})
    readers = []
    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    if reader_mode == 'default':
        monkeypatch.delenv('SFX_SCAN_REUSE_STATE_READER', raising=False)
    else:
        monkeypatch.setenv('SFX_SCAN_REUSE_STATE_READER', reader_mode)
    with connect(database) as connection:
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('current','library','indexing','now')")

    def stream(*args):
        readers.append(getattr(result, '_state_reader', None))
        assert (readers[0] is not None) == (reader_mode != '0')
        assert result._active('current')
        if outcome == 'failed':
            raise ValueError('test failure')
        if outcome in ('paused', 'cancelled'):
            if outcome == 'cancelled':
                result.requested_action = 'cancel'
            raise desktop_indexer.ScanInterrupted()

    result._stream = stream
    result._prepare_list_index = lambda *args: None
    result._run('current', 'library', root)
    assert (readers[0] is not None) == (reader_mode != '0')
    assert result._state_reader is None
    assert result._state_reader_owner is None
    if readers[0] is not None:
        with pytest.raises(sqlite3.ProgrammingError, match='closed'):
            readers[0].execute('SELECT 1')
    with connect(database) as connection:
        assert connection.execute("SELECT state FROM ai_jobs WHERE id='current'").fetchone()[0] == outcome

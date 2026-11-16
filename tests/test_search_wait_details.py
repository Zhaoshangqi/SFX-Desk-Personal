from contextlib import contextmanager
import threading
from types import SimpleNamespace

import pytest

from sfx_model_kit import search_timing
from sfx_model_kit.search_history import SearchHistory
from sfx_model_kit.semantic_text_index import SemanticTextIndex
from test_search_history import history_paths
from test_semantic_text_index import indexed
from test_desktop_store import fixture_store


@contextmanager
def active_trace(phase):
    trace = search_timing.SearchTrace()
    token = search_timing._active.set(trace)
    trace.stage(phase)
    try:
        yield trace
    finally:
        trace.finish('ok')
        search_timing._active.reset(token)


class ObservedLock:
    def __init__(self, trace, expected):
        self.trace, self.expected = trace, expected
        self.acquisitions = 0

    def acquire(self):
        assert self.trace.watch_state[1] == self.expected
        self.acquisitions += 1

    def release(self):
        pass

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *args):
        self.release()


def test_history_lock_and_sqlite_details_restore_on_error(history_paths, monkeypatch):
    history = SearchHistory(*history_paths)
    try:
        with active_trace('history') as trace:
            history._journal_lock = ObservedLock(trace, 'history_lock_wait')
            with pytest.raises(ValueError, match='original'):
                with history._journal(write=True):
                    assert trace.watch_state == ('history', 'history_sqlite_write')
                    raise ValueError('original')
            assert trace.watch_state == ('history', None)
            assert history._journal_lock.acquisitions == 1
    finally:
        history._journal_lock = threading.RLock()
        history.close()


def test_fts_lock_sync_query_and_sqlite_details(indexed):
    from sfx_model_kit.search_tree import catalog_read

    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / 'diagnostic-fts.sqlite3')
    seen = []
    try:
        with active_trace('keyword') as trace:
            cache._lock = ObservedLock(trace, 'fts_lock_wait')
            cache._open().set_trace_callback(lambda sql: seen.append((sql, trace.watch_state[1])))
            with catalog_read(database) as connection:
                assert cache.search(connection, '"armor"')
            assert trace.watch_state == ('keyword', None)
        assert any(label == 'fts_sync' and 'FROM records' in sql for sql, label in seen)
        assert any(label == 'fts_query' and ' MATCH ' in sql for sql, label in seen)
        assert any(label == 'fts_sqlite_write' and sql == 'COMMIT' for sql, label in seen)
    finally:
        cache._lock = threading.RLock()
        cache.close()


@pytest.mark.parametrize('phase', ['ann_preview', 'finalizing'])
def test_progressive_fixed_phase_and_detail_names(phase):
    with active_trace(phase) as trace:
        with search_timing.detail(phase):
            assert trace.watch_state == (phase, phase)


def test_legacy_sync_sink_blocks_but_async_search_returns(tmp_path, monkeypatch):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    entered, release, finished = threading.Event(), threading.Event(), threading.Event()

    def slow_write(root, record):
        entered.set()
        release.wait(3)

    def legacy_finally():
        try:
            return {'results': []}
        finally:
            slow_write(tmp_path, {})
            finished.set()

    legacy = threading.Thread(target=legacy_finally)
    try:
        legacy.start()
        assert entered.wait(1)
        assert not finished.is_set()
    finally:
        release.set()
        legacy.join(3)
    assert finished.is_set()
    entered.clear()
    release.clear()
    diagnostics = SearchDiagnostics(slow_write)
    monkeypatch.setattr(search_timing, '_diagnostics', diagnostics)

    @search_timing.trace_search
    def search(self):
        return {'results': []}

    try:
        result = search(SimpleNamespace(data_root=tmp_path))
        assert result['performance']['status'] == 'ok'
        assert entered.wait(1)
        assert not release.is_set()
    finally:
        release.set()
        diagnostics.close()

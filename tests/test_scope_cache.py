import sqlite3
from contextlib import closing

import pytest

from sfx_model_kit.scope_cache import DurationScope, ScopeCache
from sfx_model_kit.restart_cache import RestartCache
from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_library, add_file


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / 'scope.sqlite3'
    with closing(sqlite3.connect(':memory:')) as connection:
        connection.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA)
        add_library(connection)
        add_file(connection, 1)
        add_file(connection, 2)
        connection.commit()
        with closing(sqlite3.connect(path)) as target:
            connection.backup(target)
    return path


def select(cache, connection, params=(), where='a.available=1', cacheable=True):
    return cache.select(connection, ' FROM audio_files a', where, params, cacheable=cacheable)


def test_hit_skips_sql_and_callers_cannot_mutate_cache(catalog):
    cache = ScopeCache(catalog)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        assert select(cache, connection) == {1, 2}
        queries = []
        connection.set_trace_callback(queries.append)
        result = select(cache, connection)
        result.clear()
        assert select(cache, connection) == {1, 2}
        assert not any(query.startswith('SELECT a.id FROM') for query in queries)


def test_restart_hit_skips_scope_sql(catalog, tmp_path):
    restart = RestartCache(tmp_path / 'scope-cache.sqlite3')
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        assert select(ScopeCache(catalog, restart=restart), connection) == {1, 2}
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(ScopeCache(catalog, restart=restart), connection) == {1, 2}
        assert not any(query.startswith('SELECT a.id FROM') for query in queries)


@pytest.mark.parametrize('damage', ['revision', 'filter', 'untrusted', 'payload', 'clear'])
def test_restart_cannot_restore_invalid_scope(catalog, tmp_path, monkeypatch, damage):
    restart = RestartCache(tmp_path / 'scope-cache.sqlite3')
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        select(ScopeCache(catalog, restart=restart), connection)
        instance = ScopeCache(catalog, restart=restart)
        where = 'a.available=1'
        expected = {1, 2}
        if damage == 'revision':
            connection.execute('UPDATE audio_files SET available=0 WHERE id=1')
            expected = {2}
        elif damage == 'filter':
            where += ' AND a.id=2'
            expected = {2}
        elif damage == 'untrusted':
            connection.execute('DROP TRIGGER catalog_search_file_update')
        elif damage == 'payload':
            monkeypatch.setattr(restart, 'get', lambda key: b'broken')
        else:
            instance.clear()
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(instance, connection, where=where) == expected
        assert any(query.startswith('SELECT a.id FROM') for query in queries)


@pytest.mark.parametrize('values', [(-1, 2), (0, 2), (2, 1), (1, 1), (1, 2, 3)])
def test_restart_rejects_invalid_or_over_capacity_ids(catalog, monkeypatch, values):
    import numpy as np
    restart = RestartCache(catalog.parent / 'unused-cache.sqlite3')
    monkeypatch.setattr(restart, 'get', lambda key: np.asarray(values, dtype='<i8').tobytes())
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(ScopeCache(catalog, max_rows=2, restart=restart), connection) == {1, 2}
        assert any(query.startswith('SELECT a.id FROM') for query in queries)


def test_restart_clear_during_load_does_not_publish(catalog, monkeypatch):
    import numpy as np
    restart = RestartCache(catalog.parent / 'unused-cache.sqlite3')
    instance = ScopeCache(catalog, restart=restart)
    def cleared(key):
        instance.clear()
        return np.asarray([1], dtype='<i8').tobytes()
    monkeypatch.setattr(restart, 'get', cleared)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        assert select(instance, connection) == {1, 2}
        assert instance.entry is None


def test_revision_and_filter_invalidate(catalog):
    cache = ScopeCache(catalog)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        assert select(cache, connection) == {1, 2}
        assert select(cache, connection, (2,), 'a.id=?') == {2}
        connection.execute('UPDATE audio_files SET available=0 WHERE id=1')
        assert select(cache, connection) == {2}
        connection.rollback()
        connection.execute('BEGIN')
        assert select(cache, connection) == {1, 2}


@pytest.mark.parametrize("reason", ["non_integer", "capacity", "untrusted", "uncacheable"])
def test_duration_projection_falls_back_to_exact_sql(catalog, reason):
    cache = ScopeCache(catalog, max_rows=1 if reason == "capacity" else 10)
    base = " FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id"
    clause = "a.available=1 AND d.duration_ms<?"
    scope = DurationScope("a.available=1", (), (("<", 2000),))
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute("BEGIN")
        connection.executemany("INSERT INTO audio_details(file_id,duration_ms) VALUES(?,?)", (
            (1, 1999.5 if reason == "non_integer" else 1999), (2, 2000)))
        if reason == "untrusted":
            connection.execute("DROP TRIGGER catalog_search_details_update")
        seen = []
        connection.set_trace_callback(seen.append)
        assert cache.select(connection, base, clause, [2000], cacheable=reason != "uncacheable", duration_scope=scope) == {1}
        assert any(sql.startswith("SELECT a.id FROM audio_files") for sql in seen)
        assert cache._duration_bytes == 0


def test_duration_projection_excludes_nulls_and_explicit_clear_removes_it(catalog):
    cache = ScopeCache(catalog)
    base = " FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id"
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute("BEGIN")
        connection.execute("INSERT INTO audio_details(file_id,duration_ms) VALUES(1,2000),(2,NULL)")
        scope = DurationScope("a.available=1", (), (("<=", 2000),))
        assert cache.select(connection, base, "a.available=1 AND d.duration_ms<=?", [2000], duration_scope=scope) == {1}
        assert 0 < cache._duration_bytes <= cache.max_bytes
        cache.clear()
        assert cache._duration_entry is None and cache._duration_bytes == 0


def test_duration_projection_keeps_concurrent_pinned_revisions_separate(catalog):
    cache = ScopeCache(catalog)
    base = " FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id"
    where = "a.available=1 AND d.duration_ms<?"
    scope = DurationScope("a.available=1", (), (("<", 2000),))
    with closing(sqlite3.connect(catalog)) as writer, closing(sqlite3.connect(catalog)) as old:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("INSERT INTO audio_details(file_id,duration_ms) VALUES(1,1000),(2,3000)")
        writer.commit()
        old.execute("BEGIN")
        assert cache.select(old, base, where, [2000], duration_scope=scope) == {1}
        writer.execute("UPDATE audio_details SET duration_ms=4000 WHERE file_id=1")
        writer.commit()
        with closing(sqlite3.connect(catalog)) as fresh:
            fresh.execute("BEGIN")
            assert cache.select(fresh, base, where, [2000], duration_scope=scope) == set()
        assert cache.select(old, base, where, [2000], duration_scope=scope) == {1}


@pytest.mark.parametrize('kind', ['capacity', 'untrusted', 'uncacheable', 'clear'])
def test_safe_cache_miss(catalog, kind):
    cache = ScopeCache(catalog, max_rows=1 if kind == 'capacity' else 100)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        if kind == 'untrusted':
            connection.execute('DROP TRIGGER catalog_search_file_update')
        select(cache, connection, cacheable=kind != 'uncacheable')
        if kind == 'clear':
            cache.clear()
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(cache, connection, cacheable=kind != 'uncacheable') == {1, 2}
        assert any(query.startswith('SELECT a.id FROM') for query in queries)


def test_unpinned_rejected(catalog):
    with closing(sqlite3.connect(catalog)) as connection, pytest.raises(ValueError):
        select(ScopeCache(catalog), connection)


def test_other_catalog_cannot_hit_even_with_copied_revision(catalog, tmp_path):
    cache = ScopeCache(catalog)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        select(cache, connection)
    other = tmp_path / 'other.sqlite3'
    other.write_bytes(catalog.read_bytes())
    with closing(sqlite3.connect(other)) as connection:
        connection.execute('BEGIN')
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(cache, connection) == {1, 2}
        assert any(query.startswith('SELECT a.id FROM') for query in queries)


def test_replaced_database_cannot_reuse_old_cache(catalog):
    cache = ScopeCache(catalog)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        select(cache, connection)
    backup = catalog.with_suffix('.old')
    catalog.replace(backup)
    catalog.write_bytes(backup.read_bytes())
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        queries = []
        connection.set_trace_callback(queries.append)
        assert select(cache, connection) == {1, 2}
        assert any(query.startswith('SELECT a.id FROM') for query in queries)


def test_cancelled_selection_is_not_published(catalog, monkeypatch):
    from sfx_model_kit import scope_cache
    from sfx_model_kit.request_context import RequestCancelled
    cache = ScopeCache(catalog)
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RequestCancelled()
    monkeypatch.setattr(scope_cache, 'checkpoint', cancel)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        with pytest.raises(RequestCancelled):
            select(cache, connection)
    assert cache.entry is None


def test_budget_and_clear_during_read(catalog, monkeypatch):
    from sfx_model_kit import scope_cache
    cache = ScopeCache(catalog, max_bytes=0)
    with closing(sqlite3.connect(catalog)) as connection:
        connection.execute('BEGIN')
        assert select(cache, connection) == {1, 2}
        assert cache.entry is None
        cache.max_bytes = 1_000_000
        calls = 0
        def clear_during_read():
            nonlocal calls
            calls += 1
            if calls == 3:
                cache.clear()
        monkeypatch.setattr(scope_cache, 'checkpoint', clear_during_read)
        assert select(cache, connection) == {1, 2}
        assert cache.entry is None

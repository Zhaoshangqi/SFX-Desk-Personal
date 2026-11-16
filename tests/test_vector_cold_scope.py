import sqlite3
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit.vector_search import GenerationMapping, VectorSearchCache
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


@pytest.fixture
def cold_catalog():
    connection = sqlite3.connect(':memory:')
    connection.execute('CREATE TABLE vector_rows(generation_id TEXT,row_index INTEGER,file_id INTEGER,PRIMARY KEY(generation_id,row_index))')
    connection.execute('CREATE INDEX by_file ON vector_rows(file_id)')
    connection.executemany('INSERT INTO vector_rows VALUES(?,?,?)',
                           ((str(position // 10000), position % 10000, position + 1) for position in range(40000)))
    generations = [dict(id=str(index), row_count=10000, mapping_revision=0, matrix_path='unused') for index in range(4)]
    yield connection, generations
    connection.close()


def test_cold_broad_scope_avoids_repeated_file_id_probes(cold_catalog):
    connection, generations = cold_catalog
    statements = []
    connection.set_trace_callback(statements.append)
    actual = VectorSearchCache()._relevant_generations(connection, generations, np.arange(1, 40001))
    assert actual == {'0', '1', '2', '3'}
    assert not any('file_id IN' in statement for statement in statements)
    assert len(statements) <= len(generations)


def test_cold_broad_scope_finds_late_matches_without_opening_vectors(cold_catalog, monkeypatch):
    connection, generations = cold_catalog
    monkeypatch.setattr(VectorSearchCache, '_load', lambda *args: pytest.fail('Scope probe opened a vector file'))
    actual = VectorSearchCache()._relevant_generations(connection, generations, np.arange(9001, 19001))
    assert actual == {'0', '1'}


def test_cold_small_scope_retains_indexed_file_lookup(cold_catalog):
    connection, generations = cold_catalog
    statements = []
    connection.set_trace_callback(statements.append)
    assert VectorSearchCache()._relevant_generations(connection, generations, np.array([40000])) == {'3'}
    assert len(statements) == 1 and 'file_id IN' in statements[0]


def test_missed_generation_probe_reads_only_one_batch_before_fallback(cold_catalog):
    connection, generations = cold_catalog
    statements = []
    connection.set_trace_callback(statements.append)

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor
            self.reads = 0

        def fetchmany(self, size):
            self.reads += 1
            assert self.reads == 1, 'A cold existence probe must not scan a whole generation'
            assert size <= 800
            return self.cursor.fetchmany(size)

        def close(self):
            self.cursor.close()

    class Connection:
        def execute(self, statement, parameters):
            cursor = connection.execute(statement, parameters)
            return Cursor(cursor) if statement.startswith('SELECT file_id FROM') else cursor

    result = VectorSearchCache()._relevant_generations(Connection(), generations, np.arange(9001, 19001))
    assert result == {'0', '1'}
    assert any('file_id IN' in statement for statement in statements)


def test_pre_cancelled_cold_scope_executes_no_sql(cold_catalog):
    connection, generations = cold_catalog
    statements = []
    connection.set_trace_callback(statements.append)
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        VectorSearchCache()._relevant_generations(connection, generations, np.arange(1, 40001))
    assert statements == []


@pytest.mark.parametrize('empty', [False, True])
def test_cancel_during_probe_closes_cursor_and_does_not_probe_next(cold_catalog, empty):
    connection, generations = cold_catalog
    if empty:
        connection.execute('DELETE FROM vector_rows')
    context = RequestContext()
    calls = []
    closed = []

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchmany(self, size):
            rows = self.cursor.fetchmany(size)
            context.cancel()
            return rows

        def close(self):
            self.cursor.close()
            closed.append(True)

    class Connection:
        def execute(self, statement, parameters):
            calls.append(statement)
            return Cursor(connection.execute(statement, parameters))

    cache = VectorSearchCache()
    with request_context(context), pytest.raises(RequestCancelled):
        cache._relevant_generations(Connection(), generations, np.arange(1, 40001))
    assert len(calls) == 1
    assert closed == [True]
    assert not cache.mappings and not cache.matrices


def test_cancel_during_indexed_fallback_stops_before_next_batch(cold_catalog):
    connection, generations = cold_catalog
    context = RequestContext()
    fallback = []

    class Connection:
        def execute(self, statement, parameters):
            cursor = connection.execute(statement, parameters)
            if 'file_id IN' in statement:
                fallback.append(statement)
                context.cancel()
            return cursor

    with request_context(context), pytest.raises(RequestCancelled):
        VectorSearchCache()._relevant_generations(Connection(), generations, np.arange(9001, 19001))
    assert len(fallback) == 1


def warm_mapping(cache, generation, file_ids, revision=None):
    identity = (str(Path(generation['matrix_path']).absolute()), 0, 0, 0, 0,
                generation['row_count'], generation['mapping_revision'] if revision is None else revision)
    cache.mappings[generation['id']] = GenerationMapping(identity, np.arange(len(file_ids)), np.asarray(file_ids))


def test_mixed_valid_stale_and_cold_mappings_preserve_exact_scope(cold_catalog, monkeypatch):
    connection, generations = cold_catalog
    cache = VectorSearchCache()
    warm_mapping(cache, generations[0], np.arange(1, 10001))
    warm_mapping(cache, generations[2], np.arange(20001, 30001))
    warm_mapping(cache, generations[1], np.array([1]), revision=-1)
    monkeypatch.setattr(cache, '_load', lambda *args: pytest.fail('Scope discovery opened vectors'))
    probes = []

    class Connection:
        def execute(self, statement, parameters):
            if statement.startswith('SELECT file_id FROM'):
                probes.append(parameters[0])
            return connection.execute(statement, parameters)

    assert cache._relevant_generations(Connection(), generations, np.arange(9001, 19001)) == {'0', '1'}
    assert set(probes) == {'1', '3'}


@pytest.mark.parametrize('count,warm', [(64, 0), (65, 0), (65, 1), (66, 1)])
def test_probe_boundary_counts_only_unknown_generations(count, warm):
    connection = sqlite3.connect(':memory:')
    try:
        connection.execute('CREATE TABLE vector_rows(generation_id TEXT,row_index INTEGER,file_id INTEGER,PRIMARY KEY(generation_id,row_index))')
        connection.execute('CREATE INDEX by_file ON vector_rows(file_id)')
        connection.executemany('INSERT INTO vector_rows VALUES(?,?,?)',
                               ((str(position // 100), position % 100, position + 1) for position in range(count * 100)))
        generations = [dict(id=str(index), row_count=100, mapping_revision=0, matrix_path='unused') for index in range(count)]
        cache = VectorSearchCache()
        for index in range(warm):
            warm_mapping(cache, generations[index], np.arange(index * 100 + 1, (index + 1) * 100 + 1))
        statements = []
        connection.set_trace_callback(statements.append)
        assert cache._relevant_generations(connection, generations, np.arange(1, count * 100 + 1)) == {str(index) for index in range(count)}
        probes = [statement for statement in statements if statement.startswith('SELECT file_id FROM')]
        fallback = [statement for statement in statements if 'file_id IN' in statement]
        if count - warm == 64:
            assert len(probes) == 64
            assert not fallback
        else:
            assert not probes
            assert len(fallback) == (count * 100 + 799) // 800
    finally:
        connection.close()

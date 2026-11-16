from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_performance import search_sql


def active_generation(service):
    with connect(service.database) as connection:
        return dict(connection.execute("SELECT * FROM vector_generations WHERE state='active'").fetchone())


def mapping_reads(statements):
    return [statement for statement in statements if statement.startswith("SELECT row_index,file_id FROM vector_rows")]


def test_preparation_loads_mapping_without_scoring_and_rechecks_changes(service, search_sql):
    from sfx_model_kit.vector_search import VectorSearchCache
    baseline = service.search('door', mode='semantic')['results']
    service.vector_cache = VectorSearchCache()
    with connect(service.database) as connection:
        connection.execute('BEGIN')
        service.vector_cache.prepare(connection)
    search_sql.clear()
    assert service.search('door', mode='semantic')['results'] == baseline
    assert not mapping_reads(search_sql)
    generation = active_generation(service)
    with connect(service.database) as connection:
        connection.execute('UPDATE vector_rows SET row_index=row_index+10 WHERE generation_id=?', (generation['id'],))
        connection.execute('UPDATE vector_rows SET row_index=11-row_index WHERE generation_id=?', (generation['id'],))
    search_sql.clear()
    changed = service.search('door', mode='semantic')
    assert mapping_reads(search_sql)
    assert [row['id'] for row in changed['results']] == [row['id'] for row in reversed(baseline)]


@pytest.mark.parametrize('options', [{'max_rows': 0}, {'max_generations': 0}])
def test_preparation_respects_budget(service, search_sql, options):
    with connect(service.database) as connection:
        connection.execute('BEGIN')
        service.vector_cache.prepare(connection, **options)
    assert not mapping_reads(search_sql)
    assert not service.vector_cache.mappings


def test_preparation_requires_pinned_catalog(service):
    with connect(service.database) as connection, pytest.raises(ValueError, match='pinned'):
        service.vector_cache.prepare(connection)


def test_warm_scope_uses_mapping_membership_without_sql_probe(service, search_sql):
    first = service.search("door", mode="semantic")
    search_sql.clear()
    second = service.search("door", mode="semantic")
    assert second["results"] == first["results"]
    assert not any("SELECT DISTINCT generation_id FROM vector_rows" in statement for statement in search_sql)


def test_warm_scope_rechecks_changed_mapping_membership(service):
    first = service.search("door", mode="semantic")
    generation = active_generation(service)
    removed = first["results"][0]["id"]
    with connect(service.database) as connection:
        replacement = connection.execute("SELECT id FROM audio_files WHERE file_name='bad.wav'").fetchone()[0]
        connection.execute("UPDATE vector_rows SET file_id=? WHERE generation_id=? AND file_id=?",
                           (replacement, generation["id"], removed))
    second = service.search("door", mode="semantic")
    assert replacement in {item["id"] for item in second["results"]}
    assert removed not in {item["id"] for item in second["results"]}


def test_tiny_scope_does_not_walk_large_cached_mappings():
    from sfx_model_kit.vector_search import GenerationMapping, VectorSearchCache

    cache = VectorSearchCache()
    cache.mappings["large"] = GenerationMapping((), np.arange(5000), np.arange(1, 5001))

    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params):
            self.calls.append((statement, params))
            return [("small",)]

    connection = Connection()
    assert cache._relevant_generations(connection, [], np.array([9], dtype=np.int64)) == {"small"}
    assert len(connection.calls) == 1
    assert connection.calls[0][1] == [9]


def test_warm_queries_reuse_vector_mapping_without_changing_full_ranking(service, search_sql):
    first = service.search("door", mode="semantic")
    expected = service.search_sessions.get(first["sessionId"]).rows.copy()
    assert mapping_reads(search_sql)
    search_sql.clear()
    second = service.search("different text", mode="semantic")
    assert not mapping_reads(search_sql)
    assert service.search_sessions.get(second["sessionId"]).rows.tobytes() == expected.tobytes()


def test_non_vector_writes_keep_mapping_but_filters_remain_current(service, search_sql):
    first = service.search("door", mode="semantic")
    metal = first["results"][0]["id"]
    service.annotate(metal, favorite=True)
    search_sql.clear()
    result = service.search("door", mode="semantic", filters={"favorite": True})
    assert [item["id"] for item in result["results"]] == [metal]
    assert not mapping_reads(search_sql)


def test_changed_row_order_invalidates_only_mapping_and_keeps_old_snapshot(service, search_sql):
    first = service.search("door", mode="semantic")
    generation = active_generation(service)
    with connect(service.database) as connection:
        connection.execute("UPDATE vector_rows SET row_index=row_index+10 WHERE generation_id=?", (generation["id"],))
        connection.execute("UPDATE vector_rows SET row_index=11-row_index WHERE generation_id=?", (generation["id"],))
    search_sql.clear()
    second = service.search("door", mode="semantic")
    assert mapping_reads(search_sql)
    assert [item["id"] for item in second["results"]] == [item["id"] for item in reversed(first["results"])]
    assert service.search(session_id=first["sessionId"])["results"] == first["results"]


def test_warm_generation_reloads_changed_matrix_path(service, tmp_path):
    first = service.search("door", mode="semantic")
    generation = active_generation(service)
    replacement = tmp_path / "replacement.bin"
    original = np.fromfile(generation["matrix_path"], dtype="<f4").reshape(-1, 512)
    original[::-1].copy().tofile(replacement)
    with connect(service.database) as connection:
        connection.execute("UPDATE vector_generations SET matrix_path=? WHERE id=?", (str(replacement), generation["id"]))
    result = service.search("door", mode="semantic")
    assert [item["id"] for item in result["results"]] == [item["id"] for item in reversed(first["results"])]


def test_warm_generation_checks_matrix_size_each_time(service):
    service.search("door", mode="semantic")
    generation = active_generation(service)
    with Path(generation["matrix_path"]).open("ab") as stream:
        stream.write(b"bad-size")
    result = service.search("door", mode="semantic")
    assert not result["results"]
    assert "invalid size" in result["warning"]


@pytest.mark.parametrize("position", [-1, 2])
def test_invalid_mapping_never_wraps_or_returns_partial_matches(service, position):
    service.search("door", mode="semantic")
    generation = active_generation(service)
    with connect(service.database) as connection:
        connection.execute("UPDATE vector_rows SET row_index=? WHERE generation_id=? AND row_index=0", (position, generation["id"]))
    result = service.search("door", mode="semantic")
    assert not result["results"]
    assert "row index" in result["warning"]


def test_retired_generation_releases_cached_mapping_and_matrix(service):
    service.search("door", mode="semantic")
    generation = active_generation(service)
    assert generation["id"] in service.matrices
    with connect(service.database) as connection:
        connection.execute("UPDATE vector_generations SET state='retired'")
    assert service.search("door", mode="semantic")["total"] == 0
    assert generation["id"] not in service.matrices


def test_available_catalog_uses_covering_index_not_large_file_rows(service):
    with connect(service.database) as connection:
        plan = [row[3] for row in connection.execute("EXPLAIN QUERY PLAN SELECT a.id FROM audio_files a WHERE a.available=1")]
    assert any("COVERING INDEX" in detail and "available" in detail for detail in plan)


@pytest.mark.parametrize("table", ["detail_fts", "audio_files_fts"])
def test_fts_drives_matches_before_available_index(service, search_sql, table):
    service.search("wood", mode="keyword")
    statement = next(statement for statement in search_sql if statement.startswith("SELECT") and f"bm25({table})" in statement)
    with connect(service.database) as connection:
        plan = [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + statement)]
    assert plan[0].startswith(f"SCAN {table} VIRTUAL TABLE")
    assert any("SEARCH a USING INTEGER PRIMARY KEY" in step for step in plan)


def test_semantic_only_does_not_sort_already_ranked_candidates_again(service, monkeypatch):
    from sfx_model_kit import desktop_service

    first = service.search("door", mode="semantic")

    def unexpected_sort(*arguments, **options):
        pytest.fail("Single-source RRF must preserve its existing rank order without sorting again")

    monkeypatch.setattr(desktop_service, "sorted", unexpected_sort, raising=False)
    second = service.search("door", mode="semantic")
    assert service.search_sessions.get(second["sessionId"]).rows.tobytes() == service.search_sessions.get(first["sessionId"]).rows.tobytes()

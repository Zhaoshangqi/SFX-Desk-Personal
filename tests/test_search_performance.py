from contextlib import contextmanager

import numpy as np
import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


@pytest.fixture
def search_sql(monkeypatch):
    statements = []
    read_catalog = desktop_service.catalog_read

    @contextmanager
    def observed_connect(database):
        with read_catalog(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", observed_connect)
    return statements


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize("sort", ["relevance", "name"])
def test_search_does_not_eagerly_join_all_details(service, search_sql, mode, sort):
    result = service.search("metal", mode=mode, sort=sort)
    assert result["total"] == (1 if mode == "keyword" else 2)
    catalog = next(sql for sql in search_sql if sql.startswith("SELECT a.id") and "bm25" not in sql)
    assert "audio_details" not in catalog
    assert "duration_ms" not in catalog


def test_duration_metadata_is_loaded_only_for_complete_matches(service, search_sql):
    add_catalog(service, 850)
    result = service.search("metal", mode="keyword", sort="duration", limit=1)
    assert result["total"] == 1
    duration_reads = [sql for sql in search_sql if sql.startswith("SELECT") and "d.duration_ms" in sql]
    assert duration_reads
    assert all("a.id IN (" in sql for sql in duration_reads)


@pytest.mark.parametrize("sort", ["name", "duration", "relevance", "random"])
def test_complete_sort_membership_and_stable_pages_cross_hydration_batches(service, sort):
    add_catalog(service, 1050)
    with connect(service.database) as connection:
        rows = connection.execute("SELECT id,file_name FROM audio_files WHERE file_name LIKE 'tone-%' ORDER BY id").fetchall()
        connection.executemany("INSERT INTO audio_details(file_id,duration_ms) VALUES(?,?)",
                               [(row[0], None if position % 11 == 0 else (1050 - position) % 7)
                                for position, row in enumerate(rows)])
        expected = connection.execute("SELECT a.id,a.file_name,d.duration_ms FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id").fetchall()
    result = service.search(sort=sort, limit=1)
    pages = [service.search(session_id=result["sessionId"], offset=offset, limit=211) for offset in range(0, 1053, 211)]
    ids = [item["id"] for page in pages for item in page["results"]]
    assert result["total"] == len(ids) == len(set(ids)) == 1053
    assert set(ids) == {row[0] for row in expected}
    if sort in ("name", "relevance"):
        assert ids == [row[0] for row in sorted(expected, key=lambda row: (row[1].casefold(), row[0]))]
    elif sort == "duration":
        assert ids == [row[0] for row in sorted(expected, key=lambda row: (row[2] is None, row[2] or 0, row[0]))]
    repeated = service.search(session_id=result["sessionId"], offset=211, limit=211)
    assert repeated["results"] == pages[1]["results"]


@pytest.mark.parametrize("filters", [{"favorite": True}, {"tag": "fresh"}, {"minDuration": 2}, {"channels": 2}, {"ucs": "NEW"}])
def test_new_queries_use_current_filter_state_and_old_tokens_keep_membership(service, filters):
    first = service.search("metal", mode="semantic", sort="duration")
    metal = next(item["id"] for item in first["results"] if item["fileName"] == "metal.wav")
    assert service.search("metal", mode="semantic", filters=filters)["total"] == 0
    with connect(service.database) as connection:
        connection.execute("INSERT INTO favorites(file_id) VALUES(?)", (metal,))
        connection.execute("INSERT INTO file_tags VALUES(?,'fresh')", (metal,))
        connection.execute("UPDATE audio_details SET duration_ms=3000,channels=2,ucs_catid='NEW' WHERE file_id=?", (metal,))
    fresh = service.search("metal", mode="semantic", filters=filters)
    assert [item["id"] for item in fresh["results"]] == [metal]
    assert service.search(session_id=first["sessionId"])["total"] == 2
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (metal,))
    assert service.search("metal", mode="semantic", filters=filters)["total"] == 0


def test_warm_semantic_sees_changed_vector_membership_and_generation(service, fixture_store):
    first = service.search("door", mode="semantic")
    metal = first["results"][0]["id"]
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET size_bytes=size_bytes+1 WHERE id=?", (metal,))
    assert metal not in {item["id"] for item in service.search("door", mode="semantic")["results"]}
    database, source = fixture_store
    from sfx_model_kit.desktop_store import import_soundseeker
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert service.search("door", mode="semantic")["total"] == 2
    assert service.search(session_id=first["sessionId"])["results"][0]["id"] == metal


def test_refinement_and_scores_match_full_parent_after_sort_metadata_changes(service):
    parent = service.search("metal OR wind", mode="hybrid", limit=1)
    snapshot = service.search_sessions.get(parent["sessionId"])
    assert len(snapshot.rows) == 3
    with connect(service.database) as connection:
        wind = connection.execute("SELECT id FROM audio_files WHERE file_name='wind.wav'").fetchone()[0]
        connection.execute("UPDATE audio_details SET duration_ms=10 WHERE file_id=?", (wind,))
    refined = service.search("wind", mode="hybrid", within_session=parent["sessionId"], sort="duration", limit=1)
    assert refined["scopeTotal"] == 3
    assert refined["results"][0]["id"] == wind
    assert refined["total"] == 3
    assert np.isfinite(service.search_sessions.get(refined["sessionId"]).rows["score"]).all()

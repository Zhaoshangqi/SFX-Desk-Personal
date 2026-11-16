from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_performance import search_sql
from test_search_sessions import add_catalog


def test_page_metadata_is_one_bounded_query(service, search_sql):
    add_catalog(service, 650)
    result = service.search(limit=200)
    reads = [sql for sql in search_sql if sql.startswith("SELECT a.*,d.*")]
    assert len(result["results"]) == 200
    assert len(reads) == 1
    assert "a.id IN (" in reads[0]
    with connect(service.database) as connection:
        expected = [service._record(connection, row["id"]) for row in result["results"]]
    for actual, original in zip(result["results"], expected):
        assert {key: actual[key] for key in original} == original


def test_second_page_keeps_snapshot_order_and_bounded_query(service, search_sql):
    add_catalog(service, 650)
    first = service.search(limit=200)
    search_sql.clear()
    second = service.search(session_id=first["sessionId"], offset=200, limit=200)
    expected = service.search_sessions.get(first["sessionId"]).rows["id"][200:400].tolist()
    assert [row["id"] for row in second["results"]] == expected
    assert len([sql for sql in search_sql if sql.startswith("SELECT a.*,d.*")]) == 1

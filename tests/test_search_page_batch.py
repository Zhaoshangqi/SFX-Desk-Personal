import pytest

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_performance import search_sql
from test_search_sessions import add_catalog


@pytest.fixture
def cold_metadata_page(service, monkeypatch):
    monkeypatch.setattr(service.material_records, "get", lambda *_: None)
    return service


def assert_single_page_read(statements, ids):
    reads = [sql for sql in statements if "AS favorite FROM audio_files a LEFT JOIN audio_details d" in sql]
    assert len(reads) == 1
    _, marker, members = reads[0].partition("WHERE a.id IN (")
    assert marker
    assert list(map(int, members.removesuffix(")").split(","))) == ids


def test_page_metadata_is_one_bounded_query(cold_metadata_page, search_sql):
    service = cold_metadata_page
    add_catalog(service, 650)
    result = service.search(limit=200)
    assert len(result["results"]) == 200
    assert_single_page_read(search_sql, [row["id"] for row in result["results"]])
    with connect(service.database) as connection:
        expected = [service._record(connection, row["id"]) for row in result["results"]]
    for actual, original in zip(result["results"], expected):
        assert {key: actual[key] for key in original} == original


def test_second_page_keeps_snapshot_order_and_bounded_query(cold_metadata_page, search_sql):
    service = cold_metadata_page
    add_catalog(service, 650)
    first = service.search(limit=200)
    search_sql.clear()
    second = service.search(session_id=first["sessionId"], offset=200, limit=200)
    expected = service.search_sessions.get(first["sessionId"]).rows["id"][200:400].tolist()
    assert [row["id"] for row in second["results"]] == expected
    assert_single_page_read(search_sql, expected)

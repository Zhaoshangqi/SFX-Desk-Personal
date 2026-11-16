import json
import uuid
from contextlib import contextmanager

import pytest

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


@pytest.fixture
def categories(service):
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET ucs_category='DOORS',ucs_subcategory='Metal',ucs_catid='DOORMetl' WHERE file_id=(SELECT id FROM audio_files WHERE file_name='metal.wav')")
        connection.execute("UPDATE audio_details SET ucs_category='DOORS EXTRA',ucs_subcategory='DOORS',ucs_catid='Other' WHERE file_id=(SELECT id FROM audio_files WHERE file_name='wind.wav')")
        connection.execute("UPDATE audio_details SET ucs_category='' WHERE file_id=(SELECT id FROM audio_files WHERE file_name='bad.wav')")
    dictionary = service.model_root / "listening_mirror" / "ucs_dictionary.json"
    dictionary.parent.mkdir(parents=True)
    dictionary.write_text(json.dumps({"entries": [{"catid": "DOORMetl", "cat_zh": "门", "sub_zh": "金属"}]}), encoding="utf-8")


def test_exact_facets_use_full_snapshot_not_page_or_live_availability(service, categories):
    first = service.search(limit=1)
    service._record = lambda *args: pytest.fail("Facets must not hydrate per file")
    service.models = lambda: pytest.fail("Facets must not infer")
    service.organization.record_search = lambda *args: pytest.fail("Facets must not record history")
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0")
    expected = {"total": 3, "categories": [
        {"category": "DOORS", "categoryZh": "门", "count": 1},
        {"category": "DOORS EXTRA", "categoryZh": "", "count": 1}], "uncategorized": 1}
    assert service.search_result_facets(session_id=first["sessionId"]) == expected
    assert service.dispatch("search_result_facets", {"session_id": first["sessionId"]}) == expected


def test_primary_category_filter_is_exact_including_uncategorized(service, categories):
    assert [item["fileName"] for item in service.search(filters={"ucsCategory": "DOORS"})["results"]] == ["metal.wav"]
    assert [item["fileName"] for item in service.search(filters={"ucsCategory": "__uncategorized__"})["results"]] == ["bad.wav"]
    assert service.search(filters={"ucsCategory": ""})["total"] == 3
    assert service.search(filters={"ucsCategory": "doors"})["total"] == 0
    parent = service.search(limit=1)
    refined = service.search(mode="keyword", within_session=parent["sessionId"], filters={"ucsCategory": "DOORS"})
    assert refined["total"] == 1
    assert service.search_result_facets(session_id=refined["sessionId"])["categories"] == [{"category": "DOORS", "categoryZh": "门", "count": 1}]


def test_tree_facets_reuse_persisted_membership_without_publishing(service, categories):
    first = service.search(limit=1)
    node = service.save_search_node(str(uuid.uuid4()), first["sessionId"])
    expected = service.search_result_facets(session_id=first["sessionId"])
    service.search_sessions.snapshots.clear()
    service.models = lambda: pytest.fail("Tree facets must not infer")
    assert service.search_result_facets(tree_node_id=node["id"]) == expected
    assert not service.search_sessions.snapshots


@pytest.mark.parametrize("arguments", [{}, {"session_id": "missing"}, {"session_id": []},
    {"tree_node_id": str(uuid.uuid4())}, {"session_id": "x", "tree_node_id": "y"}])
def test_missing_invalid_or_ambiguous_snapshot_fails_closed(service, arguments):
    with pytest.raises(ValueError):
        service.search_result_facets(**arguments)


def test_expired_facets_fail_closed(service, monkeypatch):
    first = service.search()
    monkeypatch.setattr("sfx_model_kit.search_sessions.time.monotonic", lambda: 10**15)
    with pytest.raises(ValueError):
        service.search_result_facets(session_id=first["sessionId"])


@pytest.mark.parametrize("tree", [False, True])
def test_identity_validation_covers_members_beyond_visible_page(service, tree):
    first = service.search(limit=1)
    node = service.save_search_node(str(uuid.uuid4()), first["sessionId"])
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET modified_ns=modified_ns+1 WHERE file_name='wind.wav'")
    with pytest.raises(ValueError, match="身份"):
        service.search_result_facets(**({"tree_node_id": node["id"]} if tree else {"session_id": first["sessionId"]}))


def test_large_snapshot_uses_bounded_group_queries_and_same_read_transaction(service, categories, monkeypatch):
    add_catalog(service, 1100)
    first = service.search(limit=1)
    from sfx_model_kit import result_facets
    original_read = result_facets.catalog_read
    statements = []

    @contextmanager
    def observed_read(database):
        with original_read(database) as connection:
            assert connection.in_transaction
            assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(result_facets, "catalog_read", observed_read)
    service._record = lambda *args: pytest.fail("No per-file hydration")
    result = service.search_result_facets(session_id=first["sessionId"])
    assert result["total"] == 1103
    assert result["uncategorized"] == 1101
    assert sum(item["count"] for item in result["categories"]) + result["uncategorized"] == result["total"]
    grouped = [sql for sql in statements if "GROUP BY" in sql.upper()]
    assert 1 <= len(grouped) <= 3
    assert all(len(sql) < 12000 for sql in grouped)
    assert not any(sql.upper().startswith(("INSERT", "UPDATE", "DELETE", "CREATE")) for sql in statements)


def test_empty_snapshot_has_zero_facets(service):
    first = service.search(filters={"libraryIds": []})
    assert service.search_result_facets(session_id=first["sessionId"]) == {"total": 0, "categories": [], "uncategorized": 0}


def test_facets_and_identity_share_catalog_snapshot_during_concurrent_change(service, categories, monkeypatch):
    with connect(service.database) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    first = service.search()
    from sfx_model_kit import result_facets
    original_validate = result_facets.validate_members

    def validate_then_change(connection, snapshot, **kwargs):
        original_validate(connection, snapshot, **kwargs)
        with connect(service.database) as writer:
            writer.execute("UPDATE audio_details SET ucs_category='CHANGED'")
            writer.execute("UPDATE audio_files SET modified_ns=modified_ns+1")

    monkeypatch.setattr(result_facets, "validate_members", validate_then_change)
    result = service.search_result_facets(session_id=first["sessionId"])
    assert [entry["category"] for entry in result["categories"]] == ["DOORS", "DOORS EXTRA"]
    assert result["total"] == 3 and result["uncategorized"] == 1
    with pytest.raises(ValueError, match="身份"):
        service.search_result_facets(session_id=first["sessionId"])


def test_sidebar_facets_scope_composes_without_changing_legacy_contract(service, categories):
    with connect(service.database) as connection:
        original = connection.execute("SELECT id FROM libraries").fetchone()[0]
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('second','Second','E:/fixture-second','now','now')")
        connection.execute("UPDATE audio_files SET library_id='second' WHERE file_name='wind.wav'")
    all_facets = service.facets()
    assert sum(entry["count"] for entry in all_facets["categories"]) == 3
    assert service.facets(filters={}) == all_facets
    assert service.facets(filters={"libraryIds": [original, "second", original]}) == all_facets
    selected = service.facets(filters={"libraryIds": ["second"]})
    assert [(entry["category"], entry["count"]) for entry in selected["categories"]] == [("DOORS EXTRA", 1)]
    assert selected["history"] == all_facets["history"]
    assert service.facets(filters={"libraryIds": [original], "libraryId": "second"})["categories"] == []
    assert service.dispatch("facets", {"filters": {"libraryIds": []}}) == {"categories": [], "history": all_facets["history"]}
    assert service.facets() == all_facets


@pytest.mark.parametrize("filters", [{"libraryIds": None}, {"libraryIds": ["missing"]}, {"libraryIds": [True]}])
def test_sidebar_facets_invalid_scope_fails_closed(service, filters):
    with pytest.raises(ValueError):
        service.facets(filters=filters)


def test_result_category_chips_sort_by_count_without_changing_result_rank(service, categories):
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET ucs_category=CASE WHEN file_id=(SELECT id FROM audio_files WHERE file_name='wind.wav') THEN 'A_SMALL' ELSE 'Z_LARGE' END")
    first = service.search(sort="name")
    snapshot = service.search_sessions.get(first["sessionId"])
    before = snapshot.rows.tobytes()
    facets = service.search_result_facets(session_id=first["sessionId"])
    assert [(entry["category"], entry["count"]) for entry in facets["categories"]] == [("Z_LARGE", 2), ("A_SMALL", 1)]
    assert facets["total"] == 3 and facets["uncategorized"] == 0
    assert snapshot.rows.tobytes() == before
    assert service.search(session_id=first["sessionId"])["results"] == first["results"]

import uuid

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


def save_node(service, response, parent_id=None):
    return service.save_search_node(str(uuid.uuid4()), response["sessionId"], parent_id)


def test_saved_result_survives_new_service_without_model_or_history_write(service):
    add_catalog(service, 23)
    original = service.search("tone", mode="keyword", sort="random", limit=500)
    node = save_node(service, original)
    service.update_search_node(node["id"], title="金属层", offset=2, selected_id=original["results"][3]["id"], scroll_top=180, active=True)
    with connect(service.database) as connection:
        history_count = connection.execute("SELECT count(*) FROM search_history").fetchone()[0]
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    reopened.models = lambda: pytest.fail("Restoring a durable snapshot must not load a model")
    try:
        tree = reopened.list_search_nodes()
        assert tree["version"] == 1 and tree["activeId"] == node["id"]
        assert tree["nodes"][0]["title"] == "金属层"
        assert tree["nodes"][0]["offset"] == 2
        assert tree["nodes"][0]["scrollTop"] == 180
        restored = reopened.search(tree_node_id=node["id"], limit=500)
        assert restored["results"] == original["results"]
        assert restored["total"] == 23
        with connect(reopened.database) as connection:
            assert connection.execute("SELECT count(*) FROM search_history").fetchone()[0] == history_count
    finally:
        reopened.close()


def test_saved_parent_refines_full_membership_after_all_live_sessions_expire(service):
    add_catalog(service, 31)
    parent = service.search("tone", mode="keyword", limit=1)
    parent_node = save_node(service, parent)
    service.search_sessions.snapshots.clear()
    child = service.search("0030", mode="keyword", within_tree_node_id=parent_node["id"])
    assert child["scopeTotal"] == 31 and child["withinResults"] is True
    assert [entry["fileName"] for entry in child["results"]] == ["tone-0030.wav"]
    child_node = save_node(service, child, parent_node["id"])
    service.search_sessions.snapshots.clear()
    restored = service.search(tree_node_id=child_node["id"])
    assert restored["results"] == child["results"]
    assert restored["scopeTotal"] == 31


def test_catalog_growth_never_expands_a_saved_empty_result(service):
    empty = service.search("notyet", mode="keyword")
    node = save_node(service, empty)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET file_name='notyet.wav' WHERE id=(SELECT min(id) FROM audio_files)")
    restored = service.search(tree_node_id=node["id"])
    refined = service.search("notyet", mode="keyword", within_tree_node_id=node["id"])
    assert restored["total"] == 0 and refined["total"] == 0
    assert refined["scopeTotal"] == 0 and refined["withinResults"] is True


@pytest.mark.parametrize("field,value", [("path", "E:/different.wav"), ("size_bytes", 991), ("modified_ns", 992)])
def test_restore_rejects_rebound_member_outside_requested_first_page(service, field, value):
    original = service.search(sort="name", limit=500)
    node = save_node(service, original)
    with connect(service.database) as connection:
        connection.execute(f"UPDATE audio_files SET {field}=? WHERE id=?", (value, original["results"][-1]["id"]))
    with pytest.raises(ValueError):
        service.search(tree_node_id=node["id"], limit=1)
    with pytest.raises(ValueError):
        service.search("metal", mode="keyword", within_tree_node_id=node["id"])


def test_save_rejects_rebinding_between_search_and_async_capture(service):
    original = service.search(sort="name", limit=1)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET path='E:/rebound.wav' WHERE id=(SELECT max(id) FROM audio_files)")
    with pytest.raises(ValueError):
        save_node(service, original)
    assert service.list_search_nodes()["nodes"] == []


def test_duplicate_save_receipt_does_not_create_duplicate_or_reset_view(service):
    original = service.search("metal", mode="keyword")
    node_id = str(uuid.uuid4())
    saved = service.save_search_node(node_id, original["sessionId"])
    updated = service.update_search_node(node_id, title="命名不丢", collapsed=True, active=True)
    duplicate = service.save_search_node(node_id, original["sessionId"])
    assert duplicate == updated
    assert duplicate["id"] == saved["id"]
    assert len(service.list_search_nodes()["nodes"]) == 1
    other = service.search("wind", mode="keyword")
    with pytest.raises(ValueError):
        service.save_search_node(node_id, other["sessionId"])


def test_false_parent_and_mixed_restore_options_are_rejected(service):
    parent = service.search("metal", mode="keyword")
    parent_node = save_node(service, parent)
    other = save_node(service, service.search("wind", mode="keyword"))
    child = service.search("metal", mode="keyword", within_session=parent["sessionId"])
    with pytest.raises(ValueError):
        save_node(service, child, other["id"])
    saved_child = save_node(service, child, parent_node["id"])
    for params in ({"query": "wind"}, {"within_session": parent["sessionId"]}, {"session_id": child["sessionId"]}, {"retrieval_policy": {"version": 1, "mode": "all"}}):
        with pytest.raises(ValueError):
            service.search(tree_node_id=saved_child["id"], **params)


def test_saved_receipt_retry_does_not_require_a_still_live_session(service):
    original = service.search("metal", mode="keyword")
    node_id = str(uuid.uuid4())
    saved = service.save_search_node(node_id, original["sessionId"])
    service.search_sessions.snapshots.clear()
    assert service.save_search_node(node_id, original["sessionId"]) == saved


def test_descendant_requery_with_deleted_persistent_parent_fails_closed(service):
    baseline = service.search("wind", mode="keyword")
    parent = service.search("metal", mode="keyword")
    parent_node = save_node(service, parent)
    service.delete_search_node(parent_node["id"])
    with pytest.raises(ValueError):
        service.search("wind", mode="keyword", within_tree_node_id=parent_node["id"])
    assert service.search("wind", mode="keyword")["results"] == baseline["results"]


def test_delete_subtree_preserves_unrelated_nodes_and_never_deletes_assets(service):
    parent = service.search("metal", mode="keyword")
    parent_node = save_node(service, parent)
    child_node = save_node(service, service.search("metal", mode="keyword", within_session=parent["sessionId"]), parent_node["id"])
    other_node = save_node(service, service.search("wind", mode="keyword"))
    service.update_search_node(child_node["id"], active=True)
    with connect(service.database) as connection:
        before = [tuple(row) for row in connection.execute("SELECT * FROM audio_files ORDER BY id")]
    deleted = service.delete_search_node(parent_node["id"])
    assert set(deleted["deletedIds"]) == {parent_node["id"], child_node["id"]}
    assert [entry["id"] for entry in service.list_search_nodes()["nodes"]] == [other_node["id"]]
    with connect(service.database) as connection:
        assert [tuple(row) for row in connection.execute("SELECT * FROM audio_files ORDER BY id")] == before
    with pytest.raises(ValueError):
        service.search(tree_node_id=child_node["id"])

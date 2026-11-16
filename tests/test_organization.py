import pytest

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store


def ids(service):
    return [item["id"] for item in service.search()["results"]]


def test_batch_tags_and_favorite_notes_are_atomic_and_searchable(service):
    first, second, _ = ids(service)
    service.dispatch("batch_annotate", {"file_ids": [first, second], "add_tags": ["战斗", "金属"], "favorite": True, "note": "第一轮候选"})
    service.dispatch("batch_annotate", {"file_ids": [first], "remove_tags": ["金属"], "add_tags": ["大招"]})
    assert service.detail(first)["tags"] == ["大招", "战斗"]
    assert service.detail(first)["favoriteNote"] == "第一轮候选"
    assert len(service.search(filters={"tag": "战斗", "favorite": True})["results"]) == 2
    with pytest.raises(ValueError):
        service.dispatch("batch_annotate", {"file_ids": [first, 999999], "favorite": False})
    assert service.detail(first)["favorite"]


def test_collection_tree_rejects_cycles_and_nonempty_delete(service):
    parent = service.dispatch("save_collection", {"name": "项目", "kind": "folder"})
    child = service.dispatch("save_collection", {"name": "战斗", "kind": "folder", "parent_id": parent["id"]})
    playlist = service.dispatch("save_collection", {"name": "打击", "kind": "playlist", "parent_id": child["id"], "description": "金属打击候选"})
    with pytest.raises(ValueError, match="循环"):
        service.dispatch("save_collection", {"collection_id": parent["id"], "name": "项目", "kind": "folder", "parent_id": child["id"], "expected_revision": parent["revision"]})
    with pytest.raises(ValueError, match="非空"):
        service.dispatch("delete_collection", {"collection_id": parent["id"], "expected_revision": parent["revision"]})
    with pytest.raises(ValueError):
        service.dispatch("save_collection", {"name": "错误位置", "kind": "folder", "parent_id": playlist["id"]})
    assert len(service.dispatch("organization", {})["collections"]) == 3


def test_playlist_order_exact_membership_revision_and_search(service):
    first, second, third = ids(service)
    playlist = service.dispatch("save_collection", {"name": "待选", "kind": "playlist"})
    added = service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], "add_ids": [third, first, second, first]})
    assert [item["id"] for item in service.dispatch("playlist_items", {"collection_id": playlist["id"]})["items"]] == [third, first, second]
    with pytest.raises(ValueError, match="更新"):
        service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], "remove_ids": [first]})
    with pytest.raises(ValueError):
        service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": added["revision"], "order": [first, first, third]})
    ordered = service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": added["revision"], "order": [second, third, first]})
    service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": ordered["revision"], "remove_ids": [third]})
    assert {item["id"] for item in service.search(filters={"playlistId": playlist["id"]})["results"]} == {first, second}
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (first,))
    assert service.dispatch("playlist_items", {"collection_id": playlist["id"]})["items"][1]["available"] is False


def test_saved_search_preserves_options_without_silent_overwrite(service):
    options = {"query": "metal", "mode": "hybrid", "filters": {"tag": "金属"}, "sort": "relevance"}
    service.dispatch("save_search", {"name": "金属碰撞", "options": options})
    with pytest.raises(ValueError):
        service.dispatch("save_search", {"name": "金属碰撞", "options": {"query": "wrong"}})
    assert service.dispatch("organization", {})["savedSearches"][0]["options"] == options
    with pytest.raises(ValueError):
        service.dispatch("save_search", {"name": "bad", "options": {"query": "metal", "filters": {"unknown": "ignored"}}})


def test_empty_collection_delete_never_removes_audio_and_sibling_order_is_exact(service):
    folders = [service.dispatch("save_collection", {"name": name, "kind": "folder"}) for name in ("A", "B", "C")]
    service.dispatch("reorder_collections", {"parent_id": None, "ordered_ids": [item["id"] for item in reversed(folders)]})
    assert [item["name"] for item in service.dispatch("organization", {})["collections"]] == ["C", "B", "A"]
    with pytest.raises(ValueError):
        service.dispatch("reorder_collections", {"parent_id": None, "ordered_ids": [folders[0]["id"]]})
    service.dispatch("delete_collection", {"collection_id": folders[0]["id"], "expected_revision": folders[0]["revision"]})
    assert service.health()["files"] == 3


def test_library_favorite_and_recent_events_persist(service):
    first = ids(service)[0]
    library_id = service.detail(first)["libraryId"]
    service.dispatch("favorite_library", {"library_id": library_id, "favorite": True})
    service.dispatch("record_interaction", {"file_ids": [first], "action": "play"})
    summary = service.dispatch("organization", {})
    assert summary["favoriteLibraries"] == [library_id]
    assert summary["recent"][0]["fileId"] == first
    assert summary["recent"][0]["action"] == "play"


def test_moving_folder_checks_whole_subtree_depth_before_writing(service):
    branch = service.dispatch("save_collection", {"name": "移动分支", "kind": "folder"})
    leaf = service.dispatch("save_collection", {"name": "分支列表", "kind": "playlist", "parent_id": branch["id"]})
    parent = None
    for depth in range(31):
        parent = service.dispatch("save_collection", {"name": f"层 {depth + 1}", "kind": "folder", "parent_id": parent["id"] if parent else None})
    with pytest.raises(ValueError, match="32"):
        service.dispatch("save_collection", {"collection_id": branch["id"], "expected_revision": branch["revision"], "name": "不能移动", "kind": "folder", "parent_id": parent["id"]})
    with connect(service.database) as connection:
        unchanged = connection.execute("SELECT * FROM collections WHERE id=?", (branch["id"],)).fetchone()
        assert unchanged["parent_id"] is None and unchanged["name"] == "移动分支"
        assert unchanged["revision"] == branch["revision"]
    moved = service.dispatch("save_collection", {"collection_id": branch["id"], "expected_revision": branch["revision"], "name": branch["name"], "kind": "folder", "parent_id": parent["parent_id"]})
    assert moved["parent_id"] == parent["parent_id"]
    assert service.dispatch("playlist_items", {"collection_id": leaf["id"]})["total"] == 0


@pytest.mark.parametrize("malformed", ["order_float", "order_nested", "move_float", "before_float", "before_without_move"])
def test_playlist_rejects_malformed_order_ids_atomically(service, malformed):
    selected = ids(service)
    playlist = service.dispatch("save_collection", {"name": "严格顺序", "kind": "playlist"})
    playlist = service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], "add_ids": selected})
    params = {
        "order_float": {"order": [float(selected[0]), *selected[1:]]},
        "order_nested": {"order": [[selected[0]], *selected[1:]]},
        "move_float": {"move_id": float(selected[0])},
        "before_float": {"move_id": selected[0], "before_id": float(selected[1])},
        "before_without_move": {"before_id": selected[1]},
    }[malformed]
    with pytest.raises(ValueError):
        service.dispatch("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], **params})
    page = service.dispatch("playlist_items", {"collection_id": playlist["id"]})
    assert [item["id"] for item in page["items"]] == selected
    assert page["collection"]["revision"] == playlist["revision"]


def test_collection_order_rejects_nonstring_ids(service):
    with pytest.raises(ValueError):
        service.dispatch("reorder_collections", {"parent_id": None, "ordered_ids": [["not-an-id"]]})

import copy
import sqlite3
import uuid

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


def save(service, response, parent_id=None, node_id=None):
    return service.save_search_node(node_id or str(uuid.uuid4()), response["sessionId"], parent_id)


def deny_inference(*arguments, **keywords):
    pytest.fail("Durable restore must not infer, translate, or record search history")


def test_search_keeps_authoritative_options_and_signatures_private(service):
    filters = {"extension": "wav"}
    response = service.search("metal", mode="keyword", filters=filters, limit=1)
    snapshot = service.search_sessions.get(response["sessionId"])
    assert getattr(snapshot, "executed_options", None) == {
        "query": "metal", "mode": "keyword", "filters": {"extension": "wav"}, "sort": "relevance"}
    assert isinstance(snapshot.member_signatures, bytes)
    assert len(snapshot.member_signatures) == len(snapshot.rows) * 32
    filters["extension"] = "mp3"
    assert snapshot.executed_options["filters"]["extension"] == "wav"
    assert snapshot.parent_binding is None
    assert not {"executed_options", "member_signatures", "parent_binding", "options", "binding"} & response.keys()


@pytest.mark.parametrize("method", ["list_search_nodes", "save_search_node", "update_search_node", "delete_search_node"])
def test_tree_methods_use_existing_serialized_maintenance_lane(method):
    assert METHOD_LANES.get(method) == "maintenance"


def test_snapshot_bytes_and_frozen_diagnostics_survive_restart(service):
    response = service.search("door", mode="semantic", retrieval_policy={"version": 1, "mode": "auto"})
    snapshot = service.search_sessions.get(response["sessionId"])
    expected_rows = snapshot.rows.tobytes()
    expected_metadata = copy.deepcopy(snapshot.metadata)
    node = save(service, response)
    response["retrieval"]["reason"] = "client-tampering"
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        reopened.models = deny_inference
        reopened.translate = deny_inference
        reopened.organization.record_search = deny_inference
        restored = reopened.search(tree_node_id=node["id"])
        recovered = reopened.search_sessions.get(restored["sessionId"])
        assert recovered.rows.tobytes() == expected_rows
        assert not recovered.rows.flags.writeable
        assert recovered.metadata == expected_metadata
        assert restored["retrieval"]["reason"] != "client-tampering"
        assert not {"options", "parent_binding", "member_signatures", "executed_options"} & restored.keys()
    finally:
        reopened.close()


def test_lost_ack_retry_survives_restart_and_expired_session_without_resetting_view(service):
    response = service.search("metal", mode="keyword")
    node = save(service, response)
    updated = service.update_search_node(node["id"], title="keep", collapsed=True, active=True)
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        assert reopened.save_search_node(node["id"], response["sessionId"]) == updated
        assert reopened.list_search_nodes()["activeId"] == node["id"]
        with pytest.raises(ValueError):
            reopened.save_search_node(node["id"], str(uuid.uuid4()))
        with pytest.raises(ValueError):
            reopened.save_search_node(node["id"], response["sessionId"], str(uuid.uuid4()))
    finally:
        reopened.close()


def test_restored_live_parent_keeps_strict_durable_binding_across_restart(service):
    root = save(service, service.search("metal", mode="keyword"))
    other = save(service, service.search("metal", mode="keyword"))
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        restored = reopened.search(tree_node_id=root["id"])
        child = reopened.search("metal", mode="keyword", within_session=restored["sessionId"])
        with pytest.raises(ValueError):
            save(reopened, child, other["id"])
        with pytest.raises(ValueError):
            save(reopened, child)
        saved = save(reopened, child, root["id"])
        assert saved["parentId"] == root["id"]
    finally:
        reopened.close()


def test_query_to_save_rebinding_outside_page_does_not_reassign_identity(service):
    add_catalog(service, 11)
    response = service.search("tone", mode="keyword", limit=1)
    snapshot = service.search_sessions.get(response["sessionId"])
    identities = getattr(snapshot, "member_signatures", None)
    assert identities is not None, "Identity must be captured before asynchronous save"
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET path='E:/replacement.wav' WHERE id=?", (int(snapshot.rows[-1]["id"]),))
    assert snapshot.member_signatures == identities
    with pytest.raises(ValueError):
        save(service, response)
    assert service.list_search_nodes()["nodes"] == []


@pytest.mark.parametrize("attribute,limit", [("max_nodes", 1), ("max_rows", 3), ("max_bytes", 1)])
def test_each_durable_budget_rejects_without_evicting_nodes_or_live_sessions(service, attribute, limit):
    original = service.search()
    node = save(service, original)
    later = service.search()
    before = list(service.search_sessions.snapshots)
    setattr(service.search_tree, attribute, limit)
    with pytest.raises(ValueError, match="容量|capacity|预算"):
        save(service, later)
    assert list(service.search_sessions.snapshots) == before
    setattr(service.search_tree, attribute, {"max_nodes": 32, "max_rows": 2_000_000, "max_bytes": 128 * 1024 * 1024}[attribute])
    assert [entry["id"] for entry in service.list_search_nodes()["nodes"]] == [node["id"]]


def test_byte_budget_includes_signatures_and_json_not_just_rows(service):
    response = service.search()
    service.list_search_nodes()
    service.search_tree.max_bytes = service.search_sessions.get(response["sessionId"]).rows.nbytes
    with pytest.raises(ValueError, match="容量|capacity|预算"):
        save(service, response)
    assert service.list_search_nodes()["nodes"] == []


@pytest.mark.parametrize("updates", [
    {"title": 3}, {"title": "x" * 121}, {"collapsed": 1}, {"offset": True},
    {"offset": -1}, {"selected_id": True}, {"selected_id": 999999},
    {"scroll_top": float("nan")}, {"scroll_top": float("inf")}, {"scroll_top": -1}, {"active": 1},
])
def test_view_rejects_invalid_types_and_nonmembers_without_mutation(service, updates):
    node = save(service, service.search())
    before = service.list_search_nodes()
    with pytest.raises(ValueError):
        service.update_search_node(node["id"], **updates)
    assert service.list_search_nodes() == before


def test_corrupt_sidecar_is_not_replaced_or_treated_as_empty_scope(service):
    root = save(service, service.search("metal", mode="keyword"))
    path = service.search_tree.path
    path.write_bytes(b"not a sqlite database")
    before = path.read_bytes()
    for operation in (service.list_search_nodes, lambda: service.search(tree_node_id=root["id"]),
                      lambda: service.search("wind", mode="keyword", within_tree_node_id=root["id"])):
        with pytest.raises(ValueError, match="损坏|corrupt|数据库|存储"):
            operation()
    assert path.read_bytes() == before


def test_commit_fault_rolls_back_and_retry_uses_the_original_snapshot(service, monkeypatch):
    response = service.search("metal", mode="keyword")
    service.list_search_nodes()
    original_connect = service.search_tree._connect

    def denied_connect(*arguments, **keywords):
        connection = original_connect(*arguments, **keywords)
        connection.set_authorizer(lambda action, first, second, database, trigger:
                                 sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and first == "COMMIT" else sqlite3.SQLITE_OK)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(service.search_tree, "_connect", denied_connect)
        with pytest.raises(ValueError, match="存储|保存|database|commit"):
            save(service, response)
    assert service.list_search_nodes()["nodes"] == []
    service.models = deny_inference
    assert save(service, response)["total"] == response["total"]


def test_cancelled_save_does_not_commit_or_drop_previous_node(service):
    root = save(service, service.search())
    response = service.search()
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        save(service, response)
    assert [entry["id"] for entry in service.list_search_nodes()["nodes"]] == [root["id"]]


def test_cancellation_after_sql_commit_gate_reports_committed(service, monkeypatch):
    response = service.search()
    service.list_search_nodes()
    original_commit = service.search_tree._commit
    context = RequestContext()
    observed = []

    def observed_commit(connection):
        original_commit(connection)
        observed.append(context.cancel())

    with monkeypatch.context() as patch:
        patch.setattr(service.search_tree, "_commit", observed_commit)
        with request_context(context):
            node = save(service, response)
    assert observed == ["committed"]
    assert service.list_search_nodes()["nodes"][0]["id"] == node["id"]


def test_restore_and_refine_missing_durable_parent_are_fail_closed(service):
    missing = str(uuid.uuid4())
    for parameters in ({"tree_node_id": missing}, {"within_tree_node_id": missing, "query": "metal", "mode": "keyword"}):
        with pytest.raises(ValueError):
            service.search(**parameters)
    assert not service.search_sessions.snapshots


def test_restore_rejects_deleted_member_without_publishing_a_partial_session(service):
    response = service.search()
    node = save(service, response)
    with connect(service.database) as connection:
        connection.execute("DELETE FROM audio_files WHERE id=?", (response["results"][-1]["id"],))
    before = list(service.search_sessions.snapshots)
    with pytest.raises(ValueError):
        service.search(tree_node_id=node["id"], limit=1)
    assert list(service.search_sessions.snapshots) == before

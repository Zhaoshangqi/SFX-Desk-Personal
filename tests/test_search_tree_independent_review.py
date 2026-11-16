import sqlite3
import uuid

import numpy as np
import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_sessions import ROW_TYPE, SearchSessions
from sfx_model_kit.search_tree import (
    CHUNK_ROWS,
    MAX_BYTES,
    MAX_NODES,
    MAX_ROWS,
    SearchTree,
    capture_signatures,
    catalog_read,
)
from test_desktop_service import service
from test_desktop_store import fixture_store


@pytest.fixture
def tree_case(tmp_path):
    database = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE audio_files(id INTEGER PRIMARY KEY,library_id TEXT,path TEXT,size_bytes INTEGER,modified_ns INTEGER)")
        connection.executemany("INSERT INTO audio_files VALUES(?,?,?,?,?)", [
            (number, "library", f"E:/synthetic-only/{number}.wav", 10, 20)
            for number in range(1, 7)
        ])
    return SearchTree(database, tmp_path / "tree.sqlite3"), SearchSessions()


def accepted(tree, sessions, members=(1, 2, 3), parent=None):
    with catalog_read(tree.database) as connection:
        signatures = capture_signatures(connection, members)
    return sessions.publish(sessions.prepare(
        [(member, float(member)) for member in members], {}, {},
        {"retrieval": {"reason": "frozen", "nested": ["original"]}},
        executed_options={"query": "", "mode": "hybrid", "filters": {}, "sort": "relevance"},
        member_signatures=signatures,
        parent_binding=(parent.binding, parent.tree_node_id) if parent else None,
    ))


def persist(tree, sessions, snapshot, parent_id=None):
    return tree.save(str(uuid.uuid4()), snapshot.token, parent_id, sessions)


def test_failed_sql_commit_does_not_claim_committed_to_cancel(tree_case, monkeypatch):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    tree.list()
    original_connect = tree._connect
    context = RequestContext()
    context.start()

    def deny_commit(**keywords):
        connection = original_connect(**keywords)
        connection.set_authorizer(lambda action, first, second, database, trigger:
                                  sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and first == "COMMIT" else sqlite3.SQLITE_OK)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(tree, "_connect", deny_commit)
        with request_context(context), pytest.raises(ValueError):
            persist(tree, sessions, snapshot)
    assert tree.list()["nodes"] == []
    assert context.cancel() != "committed", "SQLite rolled back, but RequestContext cancellation state is still committed"


def test_missing_state_row_is_a_controlled_store_error(tree_case):
    tree, sessions = tree_case
    persist(tree, sessions, accepted(tree, sessions))
    with sqlite3.connect(tree.path) as connection:
        connection.execute("DELETE FROM state")
    with pytest.raises(ValueError):
        SearchTree(tree.database, tree.path).list()


@pytest.mark.parametrize("field,value", [("checksum", "wrong-type"), ("rows", "wrong-type"), ("signatures", "wrong-type")])
def test_sqlite_dynamic_blob_types_fail_closed(tree_case, field, value):
    tree, sessions = tree_case
    node = persist(tree, sessions, accepted(tree, sessions))
    with sqlite3.connect(tree.path) as connection:
        connection.execute(f"UPDATE chunks SET {field}=?", (value,))
    before = list(sessions.snapshots)
    with pytest.raises(ValueError):
        SearchTree(tree.database, tree.path).load(node["id"], sessions)
    assert list(sessions.snapshots) == before


def test_lost_ack_retry_does_not_acknowledge_corrupted_payload(tree_case):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    node = persist(tree, sessions, snapshot)
    with sqlite3.connect(tree.path) as connection:
        connection.execute("UPDATE chunks SET rows=zeroblob(length(rows))")
    sessions.snapshots.clear()
    restarted = SearchTree(tree.database, tree.path)
    with pytest.raises(ValueError):
        restarted.save(node["id"], snapshot.token, None, sessions)


@pytest.mark.parametrize("field,value", [("library_id", "rebound"), ("size_bytes", 11), ("modified_ns", 21)])
def test_accepted_identity_is_not_reassigned_at_save(tree_case, field, value):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    signatures = snapshot.member_signatures
    with sqlite3.connect(tree.database) as connection:
        connection.execute(f"UPDATE audio_files SET {field}=? WHERE id=3", (value,))
    with pytest.raises(ValueError):
        persist(tree, sessions, snapshot)
    assert snapshot.member_signatures == signatures
    assert tree.list()["nodes"] == []


def test_identical_parent_alias_cannot_replace_restored_binding(tree_case):
    tree, sessions = tree_case
    parent = accepted(tree, sessions)
    first = persist(tree, sessions, parent)
    alias = persist(tree, sessions, parent)
    restarted = SearchTree(tree.database, tree.path)
    restored = restarted.load(first["id"], SearchSessions())
    child = accepted(tree, sessions, members=(2,), parent=restored)
    with pytest.raises(ValueError):
        persist(restarted, sessions, child, alias["id"])
    saved = persist(restarted, sessions, child, first["id"])
    assert restarted.load(saved["id"], SearchSessions()).parent_binding == (parent.binding, first["id"])


def test_public_options_and_restored_metadata_do_not_alias_saved_state(tree_case):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    node = persist(tree, sessions, snapshot)
    node["options"]["filters"]["extension"] = "mp3"
    restored = tree.load(node["id"], sessions)
    restored.metadata["retrieval"]["nested"].append("mutated")
    restored.executed_options["query"] = "mutated"
    another = tree.load(node["id"], sessions)
    assert another.metadata["retrieval"]["nested"] == ["original"]
    assert another.executed_options["query"] == ""
    assert tree.list()["nodes"][0]["options"]["filters"] == {}
    assert not {"binding", "parentBinding", "member_signatures", "metadata", "sessionId"} & node.keys()


def test_receipt_retry_preserves_view_and_rejects_expired_unknown_token(tree_case):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    node = persist(tree, sessions, snapshot)
    view = tree.update(node["id"], offset=2, selected_id=3, scroll_top=12345, title="kept", active=True)
    sessions.snapshots.clear()
    restarted = SearchTree(tree.database, tree.path)
    assert restarted.save(node["id"], snapshot.token, None, sessions) == view
    with pytest.raises(ValueError):
        restarted.save(node["id"], str(uuid.uuid4()), None, sessions)
    assert restarted.list()["activeId"] == node["id"]


def test_real_node_limit_includes_empty_snapshots_without_eviction(tree_case):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions, members=())
    nodes = [persist(tree, sessions, snapshot)["id"] for unused in range(MAX_NODES)]
    with pytest.raises(ValueError):
        persist(tree, sessions, snapshot)
    assert [node["id"] for node in tree.list()["nodes"]] == nodes


def test_aggregate_rows_cannot_hide_behind_per_node_limit(tree_case):
    tree, sessions = tree_case
    for unused in range(2):
        persist(tree, sessions, accepted(tree, sessions, members=()))
    with sqlite3.connect(tree.path) as connection:
        connection.execute("UPDATE nodes SET row_count=?", (MAX_ROWS // 2 + 1,))
    with pytest.raises(ValueError):
        SearchTree(tree.database, tree.path).list()


def test_signature_json_and_receipt_bytes_are_charged_atomically(tree_case):
    tree, sessions = tree_case
    snapshot = accepted(tree, sessions)
    persist(tree, sessions, snapshot)
    with tree._transaction() as connection:
        baseline = tree._budget(connection)[2]
    tree.max_bytes = baseline + snapshot.rows.nbytes + len(snapshot.member_signatures)
    with pytest.raises(ValueError):
        persist(tree, sessions, snapshot)
    with tree._transaction() as connection:
        assert tree._budget(connection)[2] == baseline


def test_overlarge_chunk_is_rejected_before_numpy_materialization(tree_case, monkeypatch):
    tree, sessions = tree_case
    node = persist(tree, sessions, accepted(tree, sessions))
    with sqlite3.connect(tree.path) as connection:
        connection.execute("UPDATE chunks SET rows=zeroblob(?), signatures=zeroblob(?)", (CHUNK_ROWS * ROW_TYPE.itemsize + 32,) * 2)
    def reject_allocation(*arguments, **keywords):
        pytest.fail("Malformed oversized chunk reached numpy decoding")
    monkeypatch.setattr(np, "frombuffer", reject_allocation)
    with pytest.raises(ValueError):
        tree.load(node["id"], sessions)


def test_large_multichunk_view_accepts_last_member_and_rejects_outsider(tree_case):
    tree, sessions = tree_case
    count = CHUNK_ROWS + 3
    with sqlite3.connect(tree.database) as connection:
        connection.executemany("INSERT INTO audio_files VALUES(?,?,?,?,?)", [
            (number, "library", f"E:/synthetic-only/{number}.wav", 10, 20)
            for number in range(7, count + 1)
        ])
    snapshot = accepted(tree, sessions, members=tuple(range(1, count + 1)))
    node = persist(tree, sessions, snapshot)
    tree.update(node["id"], offset=count - 1, selected_id=count)
    before = tree.list()
    with pytest.raises(ValueError):
        tree.update(node["id"], offset=count + 1, selected_id=count + 1)
    assert tree.list() == before
    restored = SearchTree(tree.database, tree.path).load(node["id"], SearchSessions())
    assert restored.rows.tobytes() == snapshot.rows.tobytes()


def test_documented_default_limits(tree_case):
    tree, sessions = tree_case
    assert tree.list()["limits"] == {"maxNodes": 32, "maxRows": 2_000_000, "maxBytes": 128 * 1024 * 1024}
    assert MAX_BYTES == 128 * 1024 * 1024


def test_cancellation_after_chunk_insert_rolls_back_node_and_receipt(tree_case, monkeypatch):
    tree, sessions = tree_case
    original = persist(tree, sessions, accepted(tree, sessions))
    snapshot = accepted(tree, sessions)
    node_id = str(uuid.uuid4())
    original_connect = tree._connect
    context = RequestContext()
    context.start()
    observed = []

    def cancel_during_insert(**keywords):
        connection = original_connect(**keywords)
        def trace(statement):
            if statement.startswith("INSERT INTO chunks"):
                observed.append(context.cancel())
        connection.set_trace_callback(trace)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(tree, "_connect", cancel_during_insert)
        with request_context(context), pytest.raises(RequestCancelled):
            tree.save(node_id, snapshot.token, None, sessions)
    assert observed == ["requested"]
    assert [node["id"] for node in tree.list()["nodes"]] == [original["id"]]
    with sqlite3.connect(tree.path) as connection:
        assert connection.execute("SELECT count(*) FROM receipts WHERE node_id=?", (node_id,)).fetchone()[0] == 0
    assert tree.save(node_id, snapshot.token, None, sessions)["id"] == node_id


def test_corrupt_sidecar_before_restart_does_not_kill_ordinary_search(service):
    baseline = service.search(limit=1)
    path = service.search_tree.path
    service.close()
    path.write_bytes(b"independent review synthetic corrupt sqlite")
    original = path.read_bytes()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        ordinary = reopened.search(limit=1)
        assert ordinary["total"] == baseline["total"]
        assert ordinary["results"][0]["id"] == baseline["results"][0]["id"]
        with pytest.raises(ValueError):
            reopened.list_search_nodes()
        assert path.read_bytes() == original
    finally:
        reopened.close()


def test_response_mutation_cannot_rewrite_durable_diagnostics_or_options(service):
    filters = {"extension": "wav"}
    response = service.search("metal", mode="keyword", filters=filters, limit=1)
    snapshot = service.search_sessions.get(response["sessionId"])
    original_reason = snapshot.metadata["retrieval"]["reason"]
    original_rows = snapshot.rows.tobytes()
    response["retrieval"]["reason"] = "client injected"
    response["results"][0]["id"] = 999999
    filters["extension"] = "mp3"
    node = service.save_search_node(str(uuid.uuid4()), response["sessionId"])
    restored = service.search(tree_node_id=node["id"], limit=1)
    assert restored["retrieval"]["reason"] == original_reason
    assert service.search_sessions.get(restored["sessionId"]).rows.tobytes() == original_rows
    assert node["options"]["filters"] == {"extension": "wav"}
    for result in (response, restored):
        assert not {"binding", "parentBinding", "parent_binding", "member_signatures", "executed_options"} & result.keys()

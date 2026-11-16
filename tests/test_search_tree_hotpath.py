from contextlib import closing
import sqlite3
import threading
import uuid

import pytest

from sfx_model_kit import search_tree
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_search_tree_storage_faults import storage


def test_save_budget_checks_do_not_grow_with_chunk_count(storage, monkeypatch):
    tree, sessions, snapshot = storage
    monkeypatch.setattr(search_tree, "CHUNK_ROWS", 1)
    checks = []
    original = tree._budget

    def count(connection, **kwargs):
        checks.append(kwargs)
        return original(connection, **kwargs)

    monkeypatch.setattr(tree, "_budget", count)
    identifier = str(uuid.uuid4())
    tree.save(identifier, snapshot.token, None, sessions)
    assert len(checks) <= 3
    restored = tree.load(identifier, sessions)
    assert restored.rows.tobytes() == snapshot.rows.tobytes()
    assert restored.member_signatures == snapshot.member_signatures


def test_insufficient_budget_rejects_before_any_chunk_write(storage, monkeypatch):
    tree, sessions, snapshot = storage
    tree.list()
    tree.max_bytes = 100
    inserts = []
    original = tree._connect

    def observe(**kwargs):
        connection = original(**kwargs)
        connection.set_trace_callback(lambda sql: inserts.append(sql) if sql.startswith("INSERT INTO chunks") else None)
        return connection

    monkeypatch.setattr(tree, "_connect", observe)
    with pytest.raises(search_tree.SearchTreeCapacity):
        tree.save(str(uuid.uuid4()), snapshot.token, None, sessions)
    assert not inserts
    assert tree.list()["nodes"] == []


@pytest.mark.parametrize("members", [0, 6])
def test_preflight_matches_exact_final_byte_boundary(storage, monkeypatch, members):
    tree, sessions, original = storage
    monkeypatch.setattr(search_tree, "CHUNK_ROWS", 2)
    monkeypatch.setattr(search_tree, "now", lambda: "2026-09-22T00:00:00Z")
    prepared = sessions.prepare_rows(original.rows[:members].copy(), original.metadata,
                                     executed_options=original.executed_options,
                                     member_signatures=original.member_signatures[:members * 32])
    snapshot = sessions.publish(prepared)
    tree.save(str(uuid.uuid4()), snapshot.token, None, sessions)
    with tree._transaction() as connection:
        exact_bytes = tree._budget(connection)[2]
    for delta in (0, -1):
        other = search_tree.SearchTree(tree.database, tree.path.with_name(f"boundary-{delta}.sqlite3"), max_bytes=exact_bytes + delta)
        if delta == 0:
            other.save(str(uuid.uuid4()), snapshot.token, None, sessions)
        else:
            with pytest.raises(search_tree.SearchTreeCapacity):
                other.save(str(uuid.uuid4()), snapshot.token, None, sessions)
            assert other.list()["nodes"] == []


def test_cancel_interrupts_wait_for_tree_lock(storage):
    tree, _, _ = storage
    context = RequestContext()
    entered, finished = threading.Event(), threading.Event()
    observed = []

    def blocked_request():
        with request_context(context):
            context.start()
            entered.set()
            try:
                with tree._transaction(write=True):
                    pass
                observed.append("completed")
            except RequestCancelled:
                observed.append("cancelled")
            finally:
                finished.set()

    tree.lock.acquire()
    worker = threading.Thread(target=blocked_request)
    worker.start()
    try:
        assert entered.wait(2)
        assert not finished.wait(.1)
        context.cancel()
        assert finished.wait(.5), "Cancelled request is blocked behind the history writer"
    finally:
        tree.lock.release()
        worker.join(2)
    assert observed == ["cancelled"]


def test_restore_can_read_committed_history_while_autosave_waits(storage, monkeypatch):
    tree, sessions, snapshot = storage
    existing = str(uuid.uuid4())
    incoming = str(uuid.uuid4())
    tree.save(existing, snapshot.token, None, sessions)
    entered, release, restored = threading.Event(), threading.Event(), threading.Event()
    errors = []
    original_commit = tree._commit

    def blocked_commit(connection):
        entered.set()
        assert release.wait(5)
        original_commit(connection)

    def write():
        try:
            tree.save(incoming, snapshot.token, None, sessions)
        except BaseException as error:
            errors.append(error)

    def read():
        try:
            recovered = tree.load(existing, sessions)
            assert recovered.rows.tobytes() == snapshot.rows.tobytes()
            assert [node["id"] for node in tree.list()["nodes"]] == [existing]
            restored.set()
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(tree, "_commit", blocked_commit)
    writer = threading.Thread(target=write)
    reader = threading.Thread(target=read)
    writer.start()
    try:
        assert entered.wait(2)
        reader.start()
        assert restored.wait(1), "History restore waits behind unrelated autosave"
    finally:
        release.set()
        writer.join(5)
        if reader.ident is not None:
            reader.join(5)
    assert not errors
    assert len(tree.list()["nodes"]) == 2


def test_existing_delete_journal_migrates_without_changing_snapshot(storage):
    tree, sessions, snapshot = storage
    identifier = str(uuid.uuid4())
    tree.save(identifier, snapshot.token, None, sessions)
    expected = tree.list()
    with closing(sqlite3.connect(tree.path)) as connection:
        assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
    reopened = search_tree.SearchTree(tree.database, tree.path)
    assert reopened.list() == expected
    assert reopened.load(identifier, sessions).rows.tobytes() == snapshot.rows.tobytes()
    with closing(sqlite3.connect(tree.path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_read_transaction_keeps_snapshot_when_writer_deletes_node(storage):
    tree, sessions, snapshot = storage
    identifier = str(uuid.uuid4())
    tree.save(identifier, snapshot.token, None, sessions)
    errors = []
    deleted = threading.Event()

    def remove():
        try:
            tree.delete(identifier)
            deleted.set()
        except BaseException as error:
            errors.append(error)

    with tree._transaction() as connection:
        header = tree._headers(connection)[identifier]
        writer = threading.Thread(target=remove)
        writer.start()
        try:
            assert deleted.wait(1)
            recovered = tree._read_snapshot(connection, header, sessions)
            assert recovered.rows.tobytes() == snapshot.rows.tobytes()
            assert recovered.member_signatures == snapshot.member_signatures
        finally:
            writer.join(2)
    assert not errors
    with pytest.raises(search_tree.SearchTreeError, match="不存在"):
        tree.load(identifier, sessions)

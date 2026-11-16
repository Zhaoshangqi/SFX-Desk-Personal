import hashlib
import json
import sqlite3
import struct
import uuid
from contextlib import closing

import pytest

from sfx_model_kit import search_tree
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_sessions import SearchSessions


@pytest.fixture
def storage(tmp_path):
    database = tmp_path / "catalog.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE audio_files(id INTEGER PRIMARY KEY,library_id TEXT,path TEXT,size_bytes INTEGER,modified_ns INTEGER)")
        connection.executemany("INSERT INTO audio_files VALUES(?,'library',?,120,0)",
                               [(number, f"E:/fixture/{number}.wav") for number in range(1, 7)])
        connection.commit()
    sessions = SearchSessions()
    tree = search_tree.SearchTree(database, tmp_path / "search-tree.sqlite3")
    with search_tree.catalog_read(database) as catalog:
        signatures = search_tree.capture_signatures(catalog, range(1, 7))
    prepared = sessions.prepare([(number, None if number == 1 else -0.0) for number in range(1, 7)], {}, {},
                                {"query": "", "withinResults": False, "scopeTotal": None},
                                executed_options={"query": "", "mode": "hybrid", "filters": {}, "sort": "relevance"},
                                member_signatures=signatures)
    return tree, sessions, sessions.publish(prepared)


def save(storage):
    tree, sessions, snapshot = storage
    return tree.save(str(uuid.uuid4()), snapshot.token, None, sessions)


def test_storage_round_trip_is_byte_exact_for_nan_and_negative_zero(storage):
    tree, sessions, snapshot = storage
    node = save(storage)
    recovered = tree.load(node["id"], sessions)
    assert recovered.rows.tobytes() == snapshot.rows.tobytes()
    assert recovered.member_signatures == snapshot.member_signatures
    assert recovered.binding == snapshot.binding
    assert recovered.token != snapshot.token


@pytest.mark.parametrize("corruption", ["metadata", "view_nan", "view_bool", "version", "row_bytes", "signature", "missing_chunk", "checksum_type", "missing_state"])
def test_corrupt_content_fails_closed_with_typed_error(storage, corruption):
    tree, sessions, snapshot = storage
    node = save(storage)
    with closing(sqlite3.connect(tree.path)) as connection:
        if corruption == "metadata":
            connection.execute("UPDATE nodes SET immutable_json='{" + '"duplicate":1,"duplicate":2' + "}'")
        elif corruption == "view_nan":
            connection.execute("UPDATE nodes SET view_json=?", ('{"scrollTop":NaN}',))
        elif corruption == "view_bool":
            view = json.loads(connection.execute("SELECT view_json FROM nodes").fetchone()[0])
            view["collapsed"] = 1
            connection.execute("UPDATE nodes SET view_json=?", (json.dumps(view),))
        elif corruption == "version":
            connection.execute("PRAGMA user_version=99")
        elif corruption == "row_bytes":
            connection.execute("UPDATE chunks SET rows=x'00'")
        elif corruption == "signature":
            connection.execute("UPDATE chunks SET signatures=zeroblob(length(signatures))")
        elif corruption == "missing_chunk":
            connection.execute("DELETE FROM chunks")
        elif corruption == "checksum_type":
            connection.execute("UPDATE nodes SET checksum='invalid text'")
        elif corruption == "missing_state":
            connection.execute("DELETE FROM state")
        connection.commit()
    before = list(sessions.snapshots)
    with pytest.raises(ValueError):
        tree.load(node["id"], sessions)
    assert list(sessions.snapshots) == before


@pytest.mark.parametrize("fault", ["database or disk is full", "disk I/O error", "database disk image is malformed"])
def test_fault_after_first_chunk_rolls_back_everything_and_retry_works(storage, monkeypatch, fault):
    tree, sessions, snapshot = storage
    tree.list()
    monkeypatch.setattr(search_tree, "CHUNK_ROWS", 2)
    original_connect = tree._connect

    class FaultConnection:
        def __init__(self, connection):
            self.connection = connection
            self.chunks = 0

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, statement, parameters=()):
            if statement.startswith("INSERT INTO chunks"):
                self.chunks += 1
                if self.chunks == 2:
                    raise sqlite3.OperationalError(fault)
            return self.connection.execute(statement, parameters)

    node_id = str(uuid.uuid4())
    with monkeypatch.context() as patch:
        patch.setattr(tree, "_connect", lambda **keywords: FaultConnection(original_connect(**keywords)))
        with pytest.raises(search_tree.SearchTreeError):
            tree.save(node_id, snapshot.token, None, sessions)
    assert tree.list()["nodes"] == []
    assert tree.save(node_id, snapshot.token, None, sessions)["total"] == 6


def test_cancel_during_chunk_preparation_rolls_back_without_receipt(storage, monkeypatch):
    tree, sessions, snapshot = storage
    tree.list()
    monkeypatch.setattr(search_tree, "CHUNK_ROWS", 2)
    original_connect = tree._connect
    context = RequestContext()

    def cancellable_connect(**keywords):
        connection = original_connect(**keywords)

        def authorize(action, first, second, database, trigger):
            if action == sqlite3.SQLITE_INSERT and first == "chunks":
                context.cancel()
            return sqlite3.SQLITE_OK

        connection.set_authorizer(authorize)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(tree, "_connect", cancellable_connect)
        with request_context(context), pytest.raises(RequestCancelled):
            save(storage)
    assert not context.committed
    assert tree.list()["nodes"] == []


def test_exact_logical_budget_counts_all_stored_json_blobs_signatures_and_receipts(storage):
    tree, sessions, snapshot = storage
    node = save(storage)
    with tree._transaction() as connection:
        count, total, payload = tree._budget(connection)
        expected = connection.execute("SELECT length(CAST(id AS BLOB))+length(CAST(immutable_json AS BLOB))+length(CAST(view_json AS BLOB))+length(checksum)+8 FROM nodes").fetchone()[0]
        expected += connection.execute("SELECT sum(length(CAST(node_id AS BLOB))+8+length(rows)+length(signatures)+length(checksum)) FROM chunks").fetchone()[0]
        expected += connection.execute("SELECT sum(length(CAST(node_id AS BLOB))+length(CAST(session_id AS BLOB))) FROM receipts").fetchone()[0]
        expected += 8
    assert (count, total, payload) == (1, 6, expected)
    tree.max_bytes = payload
    assert tree.save(node["id"], snapshot.token, None, sessions)["id"] == node["id"]
    before = tree.list()
    with pytest.raises(search_tree.SearchTreeCapacity):
        tree.update(node["id"], title="界" * 120)
    assert tree.list() == before


def test_signatures_read_only_selected_members_in_bounded_catalog_batches(storage, monkeypatch):
    tree, sessions, snapshot = storage
    monkeypatch.setattr(search_tree, "IDENTITY_BATCH", 2)

    class CatalogProbe:
        def __init__(self, connection):
            self.connection = connection
            self.batches = []

        def execute(self, statement, parameters):
            assert self.connection.in_transaction
            assert " WHERE id IN (" in statement
            assert len(parameters) <= 2
            self.batches.append(parameters)
            return self.connection.execute(statement, parameters)

    with search_tree.catalog_read(tree.database) as connection:
        probe = CatalogProbe(connection)
        signature = search_tree.capture_signatures(probe, [2, 5, 6])
        assert probe.batches == [[2, 5], [6]]
        assert len(signature) == 96
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("UPDATE audio_files SET size_bytes=9")


def test_missing_parent_row_corruption_does_not_reinterpret_child_as_root(storage):
    tree, sessions, snapshot = storage
    parent = save(storage)
    child = sessions.publish(sessions.prepare_rows(snapshot.rows, snapshot.metadata,
                             executed_options=snapshot.executed_options, member_signatures=snapshot.member_signatures,
                             parent_binding=(snapshot.binding, parent["id"])))
    node = tree.save(str(uuid.uuid4()), child.token, parent["id"], sessions)
    with closing(sqlite3.connect(tree.path)) as connection:
        connection.execute("DELETE FROM nodes WHERE id=?", (parent["id"],))
        connection.commit()
    with pytest.raises(search_tree.SearchTreeError):
        tree.load(node["id"], sessions)


def test_identity_encoding_has_version_and_unambiguous_utf8_lengths(storage):
    tree, sessions, snapshot = storage
    library, path = "库|甲", "E:/响声/门.wav"
    with closing(sqlite3.connect(tree.database)) as connection:
        connection.execute("UPDATE audio_files SET library_id=?,path=?,size_bytes=0,modified_ns=17 WHERE id=1", (library, path))
        connection.commit()
    library_bytes, path_bytes = library.encode("utf-8"), path.encode("utf-8")
    expected = hashlib.sha256(b"sfx-member-v2\0" + struct.pack("<qqqII", 1, 0, 17, len(library_bytes), len(path_bytes))
                              + library_bytes + path_bytes).digest()
    with search_tree.catalog_read(tree.database) as connection:
        assert search_tree.capture_signatures(connection, [1]) == expected


def test_identity_encoding_cannot_alias_concatenated_library_and_path(storage):
    tree, sessions, snapshot = storage
    observed = []
    for library, path in (("ab", "c"), ("a", "bc")):
        with closing(sqlite3.connect(tree.database)) as connection:
            connection.execute("UPDATE audio_files SET library_id=?,path=? WHERE id=1", (library, path))
            connection.commit()
        with search_tree.catalog_read(tree.database) as connection:
            observed.append(search_tree.capture_signatures(connection, [1]))
    assert observed[0] != observed[1]


@pytest.mark.parametrize("member", [
    (True, "library", "E:/file", 1, 1), (1, "library", "E:/file", True, 1),
    (1, "library", "E:/file", 1, 1.5), (1, "library", "E:/file", -1, 1),
    (1, "library", "E:/file", 2**64, 1), (1, "library", "E:/file", 1, 2**64),
    (1, None, "E:/file", 1, 1), (1, "library", b"not text", 1, 1),
    (1, "library", "E:/\ud800", 1, 1),
])
def test_identity_encoding_errors_remain_controlled(member):
    with pytest.raises(search_tree.SearchTreeError):
        search_tree.member_signature(member)

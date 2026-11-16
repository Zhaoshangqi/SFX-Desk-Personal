import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager

import pytest

from sfx_model_kit import search_tree
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_tree_storage_faults import storage


@contextmanager
def held_writer(database):
    entered, release = threading.Event(), threading.Event()
    errors = []

    def write():
        try:
            with closing(sqlite3.connect(database, timeout=3)) as connection:
                connection.execute("BEGIN EXCLUSIVE")
                entered.set()
                if not release.wait(5):
                    raise AssertionError("Test writer was not released")
                connection.rollback()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=write)
    worker.start()
    try:
        assert entered.wait(4), errors
        yield release
    finally:
        release.set()
        worker.join(4)
    assert not worker.is_alive()
    assert errors == []


def observe_reader(monkeypatch, database):
    opened = threading.Event()
    original_connect = sqlite3.connect
    target = database.resolve().as_uri() + "?mode=ro"

    def observed_connect(location, *arguments, **keywords):
        connection = original_connect(location, *arguments, **keywords)
        if location == target:
            opened.set()
        return connection

    monkeypatch.setattr(search_tree.sqlite3, "connect", observed_connect)
    return opened


@pytest.mark.parametrize("operation", ["search", "restore"])
def test_service_read_waits_for_short_writer_and_continues(service, monkeypatch, operation):
    original = service.search("metal", mode="keyword")
    node = service.save_search_node(str(uuid.uuid4()), original["sessionId"])
    service.history.flush(timeout=3)
    opened = observe_reader(monkeypatch, service.database)
    done = threading.Event()
    outcome = {}

    def read():
        try:
            outcome["response"] = (service.search("metal", mode="keyword") if operation == "search"
                                   else service.search(tree_node_id=node["id"]))
        except BaseException as error:
            outcome["error"] = error
        finally:
            done.set()

    with held_writer(service.database) as release:
        reader = threading.Thread(target=read)
        reader.start()
        try:
            assert opened.wait(2)
            prematurely_finished = done.wait(0.4)
            release.set()
            assert done.wait(4)
        finally:
            release.set()
            reader.join(4)
    assert not prematurely_finished, outcome
    assert "error" not in outcome, outcome
    assert outcome["response"]["results"] == original["results"]


@pytest.mark.parametrize("operation", ["search", "restore"])
def test_service_read_wait_can_be_cancelled_without_publication(service, monkeypatch, operation):
    original = service.search("metal", mode="keyword")
    node = service.save_search_node(str(uuid.uuid4()), original["sessionId"])
    service.history.flush(timeout=3)
    before = list(service.search_sessions.snapshots)
    opened = observe_reader(monkeypatch, service.database)
    context = RequestContext()
    context.start()
    done = threading.Event()
    errors = []

    def read():
        try:
            with request_context(context):
                if operation == "search":
                    service.search("metal", mode="keyword")
                else:
                    service.search(tree_node_id=node["id"])
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()

    with held_writer(service.database) as release:
        reader = threading.Thread(target=read)
        reader.start()
        try:
            assert opened.wait(2)
            started = time.monotonic()
            assert context.cancel() == "requested"
            assert done.wait(0.75), "Cancellation must not wait for a multi-second sqlite busy timeout"
            assert time.monotonic() - started < 0.75
        finally:
            release.set()
            reader.join(4)
    assert len(errors) == 1 and isinstance(errors[0], RequestCancelled), errors
    assert not context.committed
    assert list(service.search_sessions.snapshots) == before


def test_catalog_wait_has_explicit_bounded_deadline(storage, monkeypatch):
    tree, sessions, snapshot = storage
    monkeypatch.setattr(search_tree, "CATALOG_READ_TIMEOUT", 0.15, raising=False)
    with held_writer(tree.database):
        started = time.monotonic()
        with pytest.raises(search_tree.SearchTreeError, match="超时|繁忙|timeout"):
            with search_tree.catalog_read(tree.database):
                pytest.fail("Busy catalog must not yield an unestablished transaction")
        assert time.monotonic() - started < 0.75


def test_catalog_snapshot_is_pinned_before_yield_even_in_wal_mode(storage):
    tree, sessions, snapshot = storage
    with closing(sqlite3.connect(tree.database)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        with search_tree.catalog_read(tree.database) as reader:
            assert reader.in_transaction
            writer.execute("UPDATE audio_files SET path='E:/after-read-start.wav' WHERE id=1")
            writer.commit()
            assert reader.execute("SELECT path FROM audio_files WHERE id=1").fetchone()[0] == "E:/fixture/1.wav"
            assert reader.execute("PRAGMA query_only").fetchone()[0] == 1


def test_catalog_busy_error_after_yield_never_replays_query_body(storage):
    tree, sessions, snapshot = storage
    entered = []
    with pytest.raises(search_tree.SearchTreeError):
        with search_tree.catalog_read(tree.database):
            entered.append(True)
            raise sqlite3.OperationalError("database is locked")
    assert entered == [True]


def test_catalog_corruption_is_not_retried_as_lock_contention(tmp_path, monkeypatch):
    database = tmp_path / "corrupt.sqlite3"
    database.write_bytes(b"not a sqlite database")

    def no_sleep(*arguments):
        pytest.fail("Corruption is not a retryable busy condition")

    monkeypatch.setattr(time, "sleep", no_sleep)
    with pytest.raises(search_tree.SearchTreeError):
        with search_tree.catalog_read(database):
            pytest.fail("Corrupt catalog must not yield")

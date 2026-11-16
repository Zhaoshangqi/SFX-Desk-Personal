from contextlib import closing
import sqlite3
import threading

import numpy as np
import pytest

from sfx_model_kit.identity_restart import IdentityRestart
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_identity import IdentityCache
from sfx_model_kit import search_tree
from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_library, add_file


@pytest.fixture(scope="module")
def populated(tmp_path_factory):
    database = tmp_path_factory.mktemp("identity-restart") / "catalog.sqlite3"
    with closing(sqlite3.connect(":memory:")) as source:
        source.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA)
        add_library(source)
        for identifier in range(1, 8194):
            add_file(source, identifier)
        source.commit()
        with closing(sqlite3.connect(database)) as destination:
            source.backup(destination)
    return database


@pytest.fixture
def profile(populated, tmp_path):
    database = tmp_path / "catalog.sqlite3"
    with closing(sqlite3.connect(populated)) as source, closing(sqlite3.connect(database)) as destination:
        source.backup(destination)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("BEGIN")
        yield database, connection, tmp_path / "cache/identity.sqlite3"


def test_two_instances_reuse_bytes_without_sql_signature_capture(profile, monkeypatch):
    database, connection, path = profile
    requested = np.arange(4096, 0, -1)
    first = IdentityCache(restart=IdentityRestart(database, path))
    expected = first.capture(connection, requested)
    second = IdentityCache(restart=IdentityRestart(database, path))

    def forbidden(*args):
        pytest.fail("Persistent hit must not recapture SQL signatures")

    monkeypatch.setattr(search_tree, "capture_signatures", forbidden)
    assert second.capture(connection, requested) == expected
    assert second.retained_bytes == 4096 * 40
    assert not second._ids.flags.writeable and not second._signatures.flags.writeable


def test_focused_results_can_restore_existing_identity_cache(profile, monkeypatch):
    database, connection, path = profile
    IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    requested = range(2000, 0, -1)
    expected = search_tree.capture_signatures(connection, requested)
    instance = IdentityCache(restart=IdentityRestart(database, path), restore_min_rows=1024)
    monkeypatch.setattr(search_tree, 'capture_signatures', lambda *args: pytest.fail('Unexpected random catalog reads'))
    assert instance.capture(connection, requested) == expected


def test_tiny_then_large_can_load_later_once(profile, monkeypatch):
    database, connection, path = profile
    IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    store = IdentityRestart(database, path)
    original_load = store.load
    loads = []
    monkeypatch.setattr(store, "load", lambda *args: (loads.append(True), original_load(*args))[1])
    instance = IdentityCache(restart=store)
    instance.capture(connection, [1])
    assert not loads
    instance.capture(connection, range(1, 4097))
    instance.capture(connection, range(4096, 0, -1))
    assert loads == [True]


def test_failed_load_is_only_attempted_once_per_revision(profile, monkeypatch):
    database, connection, path = profile
    store = IdentityRestart(database, path)
    loads = []
    monkeypatch.setattr(store, "load", lambda *args: loads.append(True))
    instance = IdentityCache(restart=store)
    instance.capture(connection, range(1, 4097))
    instance.capture(connection, range(1, 4097))
    assert len(loads) == 1
    connection.execute("UPDATE audio_files SET modified_ns=2 WHERE id=1")
    instance.capture(connection, range(1, 4097))
    assert len(loads) == 2


def test_growth_write_gate_and_revision_invalidation(profile, monkeypatch):
    database, connection, path = profile
    store = IdentityRestart(database, path)
    original_save = store.save
    saves = []
    monkeypatch.setattr(store, "save", lambda connection, revision, ids, signatures, **kwargs:
                        (saves.append(len(ids)), original_save(connection, revision, ids, signatures, **kwargs))[1])
    instance = IdentityCache(restart=store)
    instance.capture(connection, range(1, 4096))
    assert not saves
    instance.capture(connection, [4096])
    instance.capture(connection, [4097])
    instance.capture(connection, range(4098, 8193))
    assert saves == [4096, 8192]
    connection.execute("UPDATE audio_files SET modified_ns=9 WHERE id=1")
    expected = search_tree.capture_signatures(connection, range(1, 4097))
    assert instance.capture(connection, range(1, 4097)) == expected
    assert saves == [4096, 8192, 4096]


def test_explicit_clear_permanently_disables_instance_persistence(profile, monkeypatch):
    database, connection, path = profile
    store = IdentityRestart(database, path)
    instance = IdentityCache(restart=store)
    expected = instance.capture(connection, range(1, 4097))
    instance.clear()
    monkeypatch.setattr(store, "load", lambda *args: pytest.fail("clear must disable reload"))
    monkeypatch.setattr(store, "save", lambda *args: pytest.fail("clear must disable persistence"))
    assert instance.capture(connection, range(1, 4097)) == expected


def test_concurrent_clear_during_load_cannot_publish(profile, monkeypatch):
    database, connection, path = profile
    IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    store = IdentityRestart(database, path)
    instance = IdentityCache(restart=store)
    original = store.load

    def cleared(*args):
        result = original(*args)
        thread = threading.Thread(target=instance.clear)
        thread.start()
        thread.join(3)
        assert not thread.is_alive(), "Disk load must not hold IdentityCache.lock"
        return result

    monkeypatch.setattr(store, "load", cleared)
    expected = search_tree.capture_signatures(connection, range(1, 4097))
    assert instance.capture(connection, range(1, 4097)) == expected
    assert instance.retained_rows == 0


def test_clear_during_signature_capture_prevents_memory_and_disk_publication(profile, monkeypatch):
    database, connection, path = profile
    store = IdentityRestart(database, path)
    instance = IdentityCache(restart=store)
    original = search_tree.capture_signatures

    def cleared(*args):
        result = original(*args)
        instance.clear()
        return result

    monkeypatch.setattr(search_tree, "capture_signatures", cleared)
    instance.capture(connection, range(1, 4097))
    assert instance.retained_rows == 0
    assert not path.exists()


def test_cancelled_disk_load_cannot_publish(profile, monkeypatch):
    database, connection, path = profile
    IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    store = IdentityRestart(database, path)
    original = store.load
    context = RequestContext()
    instance = IdentityCache(restart=store)

    def cancelled(*args):
        result = original(*args)
        context.cancel()
        return result

    monkeypatch.setattr(store, "load", cancelled)
    with request_context(context), pytest.raises(RequestCancelled):
        instance.capture(connection, range(1, 4097))
    assert instance.retained_rows == 0


def test_loaded_payload_over_memory_budget_is_not_retained(profile):
    database, connection, path = profile
    expected = IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    instance = IdentityCache(max_bytes=4095 * 40, restart=IdentityRestart(database, path))
    assert instance.capture(connection, range(1, 4097)) == expected
    assert instance.retained_rows == 0


def test_concurrent_clear_during_save_packing_prevents_disk_publication(profile, monkeypatch):
    database, connection, path = profile
    store = IdentityRestart(database, path)
    instance = IdentityCache(restart=store)
    original = store.save

    def cleared(*args, **kwargs):
        thread = threading.Thread(target=instance.clear)
        thread.start()
        thread.join(3)
        assert not thread.is_alive(), "Payload preparation must not hold the identity lock"
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "save", cleared)
    instance.capture(connection, range(1, 4097))
    assert instance.retained_rows == 0
    assert not path.exists()


def test_concurrent_retention_wins_over_pending_disk_load(profile, monkeypatch):
    database, connection, path = profile
    IdentityCache(restart=IdentityRestart(database, path)).capture(connection, range(1, 4097))
    store = IdentityRestart(database, path)
    instance = IdentityCache(restart=store)
    original = store.load

    def updated(*args):
        result = original(*args)
        instance.capture(connection, [8193])
        return result

    monkeypatch.setattr(store, "load", updated)
    expected = search_tree.capture_signatures(connection, range(1, 4097))
    assert instance.capture(connection, range(1, 4097)) == expected
    assert instance._ids.tolist() == [8193]


def test_cancellation_while_acquiring_publication_lock_cannot_retain(profile):
    _, connection, _ = profile
    instance = IdentityCache()
    context = RequestContext()

    class CancellingLock:
        def __init__(self):
            self.lock = threading.RLock()
            self.acquisitions = 0

        def __enter__(self):
            self.lock.acquire()
            self.acquisitions += 1
            if self.acquisitions == 2:
                context.cancel()

        def __exit__(self, *args):
            self.lock.release()

    instance.lock = CancellingLock()
    with request_context(context), pytest.raises(RequestCancelled):
        instance.capture(connection, [1, 2])
    assert instance.retained_rows == 0

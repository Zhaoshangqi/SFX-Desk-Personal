from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3
import threading

import numpy as np
import pytest

from sfx_model_kit import desktop_store
from sfx_model_kit.identity_restart import IdentityRestart
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context, checkpoint
from sfx_model_kit.search_identity import trusted_revision


@pytest.fixture
def catalog(tmp_path):
    database = tmp_path / "catalog.sqlite3"
    create_catalog(database)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("BEGIN")
        yield database, connection, trusted_revision(connection)


def create_catalog(database):
    with closing(sqlite3.connect(":memory:")) as connection:
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript(Path(desktop_store.__file__).with_name(name).read_text())
        with closing(sqlite3.connect(database)) as destination:
            connection.backup(destination)


def arrays():
    return np.array([1, 3, 8], dtype=np.int64), np.arange(96, dtype=np.uint8).reshape(3, 32)


def test_roundtrip_readonly_exact_records_and_one_entry(catalog, tmp_path):
    database, connection, revision = catalog
    path = tmp_path / "cache/identity.sqlite3"
    ids, signatures = arrays()
    store = IdentityRestart(database, path)
    store.save(connection, revision, ids, signatures)
    loaded_ids, loaded_signatures = IdentityRestart(database, path).load(connection, revision)
    np.testing.assert_array_equal(loaded_ids, ids)
    np.testing.assert_array_equal(loaded_signatures, signatures)
    assert not loaded_ids.flags.writeable and not loaded_signatures.flags.writeable
    with pytest.raises(ValueError):
        loaded_ids.flags.writeable = True
    with closing(sqlite3.connect(path)) as cache:
        payload = cache.execute("SELECT payload FROM entries").fetchone()[0]
        assert len(payload) == 40 * len(ids)
    assert store.max_bytes <= 80 * 1024 * 1024


@pytest.mark.parametrize("revision", [None, b"a" * 16, (b"short", 8), (b"a" * 16, True), (b"a" * 16, 8)])
def test_untrusted_tokens_do_not_read_or_write(catalog, tmp_path, revision):
    database, connection, _ = catalog
    path = tmp_path / "cache.sqlite3"
    store = IdentityRestart(database, path)
    store.save(connection, revision, *arrays())
    assert store.load(connection, revision) is None
    assert not path.exists()


def test_requires_pinned_matching_main_and_trusted_schema(catalog, tmp_path):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    store.save(connection, revision, *arrays())
    connection.rollback()
    assert store.load(connection, revision) is None
    other = tmp_path / "other.sqlite3"
    create_catalog(other)
    with closing(sqlite3.connect(other)) as wrong:
        wrong.execute("BEGIN")
        assert store.load(wrong, trusted_revision(wrong)) is None
    connection.execute("BEGIN")
    connection.execute("CREATE TEMP TABLE audio_files(id)")
    assert store.load(connection, revision) is None


def test_revision_and_schema_changes_miss(catalog, tmp_path):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    store.save(connection, revision, *arrays())
    connection.execute("UPDATE catalog_identity_revisions SET revision=randomblob(16)")
    changed = trusted_revision(connection)
    assert changed != revision
    assert store.load(connection, revision) is None
    assert store.load(connection, changed) is None
    store.save(connection, changed, *arrays())
    assert store.load(connection, changed) is not None
    connection.execute("CREATE TABLE unrelated_schema_change(id)")
    assert store.load(connection, trusted_revision(connection)) is None
    with closing(sqlite3.connect(store.path)) as cache:
        assert cache.execute("SELECT count(*) FROM entries").fetchone()[0] == 1


def test_replaced_database_cannot_reuse_old_entry(catalog, tmp_path):
    database, connection, revision = catalog
    path = tmp_path / "cache.sqlite3"
    store = IdentityRestart(database, path)
    store.save(connection, revision, *arrays())
    connection.rollback()
    replacement = tmp_path / "replacement.sqlite3"
    with closing(sqlite3.connect(replacement)) as writer:
        connection.backup(writer)
    connection.close()
    database.rename(tmp_path / "original.sqlite3")
    replacement.rename(database)
    with closing(sqlite3.connect(database)) as replaced:
        replaced.execute("BEGIN")
        assert trusted_revision(replaced) == revision
        assert store.load(replaced, revision) is None
        assert IdentityRestart(database, path).load(replaced, revision) is None


@pytest.mark.parametrize("mutation", ["digest", "short", "duplicate", "unsorted", "negative", "zero", "too_many", "version"])
def test_corrupt_payload_and_wrong_policy_are_misses(catalog, tmp_path, mutation):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3", max_rows=3)
    store.save(connection, revision, *arrays())
    with closing(sqlite3.connect(store.path)) as cache, cache:
        payload = bytearray(cache.execute("SELECT payload FROM entries").fetchone()[0])
        if mutation == "short":
            payload.pop()
        elif mutation == "too_many":
            payload.extend(payload[:40])
        elif mutation in ("duplicate", "unsorted", "negative", "zero"):
            value = {"duplicate": 3, "unsorted": 4, "negative": -1, "zero": 0}[mutation]
            payload[:8] = value.to_bytes(8, "little", signed=True)
        if mutation == "version":
            cache.execute("UPDATE entries SET key='other-format-version'")
        else:
            digest = "wrong" if mutation == "digest" else hashlib.sha256(payload).hexdigest()
            cache.execute("UPDATE entries SET payload=?,digest=?", (bytes(payload), digest))
    assert store.load(connection, revision) is None


def test_bounds_and_invalid_arrays_never_publish(catalog, tmp_path):
    database, connection, revision = catalog
    ids, signatures = arrays()
    store = IdentityRestart(database, tmp_path / "cache.sqlite3", max_rows=3, max_bytes=119)
    store.save(connection, revision, ids, signatures)
    assert not store.path.exists()
    for invalid_ids, invalid_signatures in ((ids.astype(np.int32), signatures), (ids[::-1], signatures),
                                            (ids, signatures.astype(np.int64)), (ids, signatures[:, :31])):
        IdentityRestart(database, store.path).save(connection, revision, invalid_ids, invalid_signatures)
        assert not store.path.exists()
    assert IdentityRestart(database, store.path, max_bytes=10**10).max_bytes == 80 * 1024 * 1024
    for kwargs in ({"max_rows": -1}, {"max_bytes": True}):
        with pytest.raises(ValueError):
            IdentityRestart(database, store.path, **kwargs)


def test_io_and_permission_failures_are_misses(catalog, tmp_path, monkeypatch):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")

    def denied(*args, **kwargs):
        raise PermissionError("fixture permission denial")

    monkeypatch.setattr(store._cache, "get", denied)
    monkeypatch.setattr(store._cache, "put", denied)
    assert store.load(connection, revision) is None
    store.save(connection, revision, *arrays())


def test_cancellation_before_or_during_load_is_never_a_hit(catalog, tmp_path, monkeypatch):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    store.save(connection, revision, *arrays())
    context = RequestContext()
    original = store._cache.get

    def cancelled(binding):
        payload = original(binding)
        context.cancel()
        return payload

    monkeypatch.setattr(store._cache, "get", cancelled)
    with request_context(context), pytest.raises(RequestCancelled):
        store.load(connection, revision)
    with request_context(context), pytest.raises(RequestCancelled):
        store.save(connection, revision, *arrays())


def test_cancellation_during_sqlite_publication_rolls_back(catalog, tmp_path, monkeypatch):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    context = RequestContext()
    original = sqlite3.connect

    def traced(*args, **kwargs):
        cache = original(*args, **kwargs)
        cache.set_trace_callback(lambda sql: context.cancel() if sql.startswith("INSERT OR REPLACE") else None)
        return cache

    monkeypatch.setattr(sqlite3, "connect", traced)
    with request_context(context), pytest.raises(RequestCancelled):
        store.save(connection, revision, *arrays())
    monkeypatch.undo()
    assert store.load(connection, revision) is None


def test_cache_cannot_alias_database_or_hardlinks(catalog, tmp_path):
    database, connection, revision = catalog
    with pytest.raises(ValueError):
        IdentityRestart(database, database)
    link = tmp_path / "alias.sqlite3"
    link.hardlink_to(database)
    store = IdentityRestart(database, link)
    store.save(connection, revision, *arrays())
    assert store.load(connection, revision) is None


def test_transaction_ending_during_load_cannot_return_arrays(catalog, tmp_path, monkeypatch):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    store.save(connection, revision, *arrays())
    original = store._cache.get

    def ended(binding):
        payload = original(binding)
        connection.rollback()
        return payload

    monkeypatch.setattr(store._cache, "get", ended)
    assert store.load(connection, revision) is None


def test_schema_tampering_invalidates_previously_trusted_revision(catalog, tmp_path):
    database, connection, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    store.save(connection, revision, *arrays())
    connection.execute("DROP TRIGGER catalog_identity_update")
    assert trusted_revision(connection) is None
    assert store.load(connection, revision) is None


def test_shared_request_context_uses_owner_before_context_lock(catalog, tmp_path):
    database, _, revision = catalog
    store = IdentityRestart(database, tmp_path / "cache.sqlite3")
    context = RequestContext()
    owner_lock = threading.RLock()
    owned, attempting = threading.Event(), threading.Event()
    failures = []

    @contextmanager
    def guard():
        attempting.set()
        acquired = owner_lock.acquire(timeout=2)
        if not acquired:
            failures.append("context/owner lock inversion")
        try:
            yield acquired
        finally:
            if acquired:
                owner_lock.release()

    def publish_memory():
        with owner_lock, request_context(context):
            owned.set()
            if not attempting.wait(4):
                failures.append("Disk publication never reached guard")
            checkpoint()

    def publish_disk():
        try:
            assert owned.wait(4)
            with closing(sqlite3.connect(database)) as connection, request_context(context):
                connection.execute("BEGIN")
                store.save(connection, revision, *arrays(), publication_guard=guard)
        except BaseException as error:
            failures.append(repr(error))

    threads = [threading.Thread(target=publish_memory), threading.Thread(target=publish_disk)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(8)
        assert not thread.is_alive()
    assert not failures

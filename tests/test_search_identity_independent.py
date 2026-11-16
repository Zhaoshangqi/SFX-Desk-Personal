import sqlite3
import threading
from contextlib import closing, contextmanager

import pytest

from sfx_model_kit.search_tree import IdentityCache, SearchTreeError, capture_signatures, catalog_read
from test_catalog_status import DESKTOP_SCHEMA, INITIAL_SCHEMA, add_file, add_library


WAIT_SECONDS = 8
MEMBER_SELECT = "SELECT id,library_id,path,size_bytes,modified_ns"


@contextmanager
def memory_catalog(version=6):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA recursive_triggers=OFF")
        connection.execute("PRAGMA temp_store=MEMORY")
        marker = f"VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
        ending = DESKTOP_SCHEMA.index(marker) + len(marker)
        connection.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA[:ending])
        add_library(connection)
        add_library(connection, "second")
        for file_id in range(1, 7):
            add_file(connection, file_id)
        connection.commit()
        yield connection


@pytest.fixture
def wal_catalog(tmp_path):
    assert not tmp_path.drive or tmp_path.drive.lower() == "e:", "Use an owned E-drive pytest basetemp"
    path = tmp_path / "catalog.sqlite3"
    with memory_catalog() as source, closing(sqlite3.connect(path)) as destination:
        source.backup(destination)
        assert destination.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    return path


@contextmanager
def writer(path):
    with closing(sqlite3.connect(path, timeout=2)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA recursive_triggers=OFF")
        try:
            yield connection
            connection.commit()
        finally:
            connection.rollback()


def raw_revision(connection):
    if connection.execute("SELECT 1 FROM main.sqlite_schema WHERE name='catalog_identity_revisions'").fetchone() is None:
        return None
    return (
        connection.execute("SELECT revision FROM main.catalog_identity_revisions WHERE id=1").fetchone()[0],
        connection.execute("PRAGMA main.schema_version").fetchone()[0],
    )


def checked_capture(instance, connection, members):
    assert connection.in_transaction
    expected = capture_signatures(connection, members)
    revision = raw_revision(connection)
    statements = []
    connection.set_trace_callback(statements.append)
    try:
        observed = instance.capture(connection, iter(members))
    finally:
        connection.set_trace_callback(None)
    assert observed == expected
    assert type(observed) is bytes
    assert len(observed) == 32 * len(members)
    return {
        "bytes": observed,
        "revision": revision,
        "reads": [statement for statement in statements if statement.startswith(MEMBER_SELECT)],
    }


def capture_path(instance, path, members):
    with catalog_read(path) as connection:
        return checked_capture(instance, connection, members)


def capture_memory(instance, connection, members):
    connection.execute("BEGIN")
    try:
        connection.execute("SELECT rootpage FROM sqlite_schema LIMIT 1").fetchall()
        return checked_capture(instance, connection, members)
    finally:
        connection.rollback()


@contextmanager
def paused_publications(monkeypatch, instance, path, names):
    gates = {
        name: {"entered": threading.Event(), "release": threading.Event(), "done": threading.Event()}
        for name in names
    }
    workers = []
    original_retain = instance._retain

    def paused_retain(*arguments, **keywords):
        gate = gates.get(threading.current_thread().name)
        if gate is not None:
            gate["entered"].set()
            assert gate["release"].wait(WAIT_SECONDS), "Publication barrier was not released"
        return original_retain(*arguments, **keywords)

    def launch(name, members):
        outcome = {}

        def run():
            try:
                outcome["capture"] = capture_path(instance, path, members)
            except BaseException as error:
                outcome["error"] = error
            finally:
                gates[name]["done"].set()

        worker = threading.Thread(target=run, name=name)
        workers.append(worker)
        worker.start()
        return outcome

    monkeypatch.setattr(instance, "_retain", paused_retain)
    try:
        yield gates, launch
    finally:
        for gate in gates.values():
            gate["release"].set()
        for worker in workers:
            worker.join(WAIT_SECONDS)
            assert not worker.is_alive(), "Independent capture thread did not exit"


def await_publication(gates, name):
    assert gates[name]["entered"].wait(WAIT_SECONDS), f"{name} did not reach the publication barrier"


def finish_capture(gates, name, outcome):
    gates[name]["release"].set()
    assert gates[name]["done"].wait(WAIT_SECONDS), f"{name} did not finish capture"
    if "error" in outcome:
        raise outcome["error"]
    return outcome["capture"]


@pytest.mark.parametrize("warm_old", [False, True], ids=["cold-A", "partial-A"])
def test_wal_old_a_cannot_overwrite_published_b(wal_catalog, monkeypatch, warm_old):
    instance = IdentityCache()
    if warm_old:
        capture_path(instance, wal_catalog, [1])
    with paused_publications(monkeypatch, instance, wal_catalog, ["old-A"]) as (gates, launch):
        old_outcome = launch("old-A", [1, 2, 3])
        await_publication(gates, "old-A")
        with writer(wal_catalog) as connection:
            connection.execute("UPDATE audio_files SET size_bytes=size_bytes+500 WHERE id IN (1,2,3)")
        newer = capture_path(instance, wal_catalog, [1, 2, 3, 4])
        older = finish_capture(gates, "old-A", old_outcome)
        assert older["revision"] != newer["revision"]
        assert older["bytes"] != newer["bytes"][:96]
        final = capture_path(instance, wal_catalog, [4, 3, 2, 1])
        assert final["revision"] == newer["revision"]
        assert final["reads"] == []


@pytest.mark.parametrize("first", ["left", "right"])
def test_same_token_disjoint_misses_never_lose_signature_alignment(wal_catalog, monkeypatch, first):
    instance = IdentityCache()
    members = {"left": [3, 1, 3], "right": [4, 2, 4]}
    second = "right" if first == "left" else "left"
    with paused_publications(monkeypatch, instance, wal_catalog, members) as (gates, launch):
        outcomes = {name: launch(name, selected) for name, selected in members.items()}
        for name in members:
            await_publication(gates, name)
        winner = finish_capture(gates, first, outcomes[first])
        loser = finish_capture(gates, second, outcomes[second])
        assert winner["revision"] == loser["revision"]
        assert capture_path(instance, wal_catalog, members[first])["reads"] == []
        merged = capture_path(instance, wal_catalog, [4, 1, 3, 2, 4])
        assert len(merged["reads"]) <= 1
        assert capture_path(instance, wal_catalog, [2, 3, 1, 4])["reads"] == []
        assert instance.retained_rows == 4
        assert not instance._ids.flags.writeable
        assert not instance._signatures.flags.writeable


@pytest.mark.parametrize("invalidation", ["clear", "trust-failure"])
def test_inflight_builder_cannot_republish_after_clear_or_trust_failure(wal_catalog, monkeypatch, invalidation):
    instance = IdentityCache()
    original = capture_path(instance, wal_catalog, [1])
    with paused_publications(monkeypatch, instance, wal_catalog, ["stale-builder"]) as (gates, launch):
        pending = launch("stale-builder", [1, 2, 3])
        await_publication(gates, "stale-builder")
        if invalidation == "clear":
            instance.clear()
        else:
            with writer(wal_catalog) as connection:
                definition = connection.execute("SELECT sql FROM sqlite_schema WHERE name='catalog_identity_update'").fetchone()[0]
                connection.execute("DROP TRIGGER catalog_identity_update")
                connection.execute("UPDATE audio_files SET modified_ns=777 WHERE id IN (1,2,3)")
            fallback = capture_path(instance, wal_catalog, [1, 2, 3])
            assert fallback["revision"][0] == original["revision"][0]
            assert fallback["revision"][1] != original["revision"][1]
            assert fallback["bytes"][:32] != original["bytes"]
            assert fallback["reads"]
        assert instance.retained_rows == 0
        older = finish_capture(gates, "stale-builder", pending)
        assert older["bytes"][:32] == original["bytes"]
        assert instance.retained_rows == 0
        if invalidation == "trust-failure":
            with writer(wal_catalog) as connection:
                connection.execute(definition)
        refreshed = capture_path(instance, wal_catalog, [1, 2, 3])
        assert refreshed["reads"]
        if invalidation == "trust-failure":
            assert refreshed["bytes"] != older["bytes"]
        assert capture_path(instance, wal_catalog, [3, 2, 1])["reads"] == []


def test_legacy_five_replacement_stays_uncached_without_schema_repair():
    instance = IdentityCache()
    with memory_catalog() as current, memory_catalog(version=5) as legacy:
        accepted = capture_memory(instance, current, [1, 2])
        legacy.execute("UPDATE audio_files SET size_bytes=900 WHERE id=2")
        legacy.commit()
        schema_before = legacy.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
        for attempt in range(2):
            observed = capture_memory(instance, legacy, [1, 2])
            assert observed["bytes"] != accepted["bytes"]
            assert observed["reads"]
            assert observed["revision"] is None
            assert instance.retained_rows == 0
        assert legacy.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 5
        assert legacy.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name").fetchall() == schema_before
        assert capture_memory(instance, current, [1, 2])["bytes"] == accepted["bytes"]


def test_coherent_backup_replacement_restores_old_identity_then_tracks_new_mutation(wal_catalog):
    instance = IdentityCache()
    accepted = capture_path(instance, wal_catalog, [1, 2, 3])
    with closing(sqlite3.connect(":memory:")) as backup:
        with closing(sqlite3.connect(wal_catalog)) as source:
            source.backup(backup)
        with writer(wal_catalog) as connection:
            connection.execute("UPDATE audio_files SET size_bytes=800 WHERE id=2")
        advanced = capture_path(instance, wal_catalog, [1, 2, 3])
        assert advanced["bytes"] != accepted["bytes"]
        with closing(sqlite3.connect(wal_catalog)) as destination:
            backup.backup(destination)
        restored = capture_path(instance, wal_catalog, [1, 2, 3])
        assert restored["revision"][0] == accepted["revision"][0]
        assert restored["bytes"] == accepted["bytes"]
        with writer(wal_catalog) as connection:
            connection.execute("UPDATE audio_files SET size_bytes=900 WHERE id=2")
        subsequent = capture_path(instance, wal_catalog, [1, 2, 3])
        assert subsequent["revision"][0] not in (accepted["revision"][0], advanced["revision"][0])
        assert subsequent["bytes"] not in (accepted["bytes"], advanced["bytes"])
        assert capture_path(instance, wal_catalog, [3, 2, 1])["reads"] == []


@pytest.mark.parametrize("alias", ["rowid", "_rowid_", "oid"])
def test_update_or_replace_rowid_alias_rotates_and_rejects_removed_member(alias):
    instance = IdentityCache()
    with memory_catalog() as connection:
        before = capture_memory(instance, connection, [1, 2, 3, 4, 5, 6])
        assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
        connection.execute(f"UPDATE OR REPLACE audio_files SET {alias}=2 WHERE id=1")
        connection.commit()
        assert raw_revision(connection)[0] != before["revision"][0]
        assert connection.execute("SELECT id FROM audio_files ORDER BY id").fetchall() == [(2,), (3,), (4,), (5,), (6,)]
        replaced = capture_memory(instance, connection, [2])
        assert replaced["bytes"] != before["bytes"][32:64]
        connection.execute("BEGIN")
        try:
            with pytest.raises(SearchTreeError):
                instance.capture(connection, [2, 1])
        finally:
            connection.rollback()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("operation", ["delete", "replace"])
def test_library_cascade_rotates_with_recursive_triggers_off(operation):
    instance = IdentityCache()
    with memory_catalog() as connection:
        before = capture_memory(instance, connection, [1, 6])
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
        if operation == "delete":
            connection.execute("DELETE FROM libraries WHERE id='library'")
        else:
            connection.execute("INSERT OR REPLACE INTO libraries(id,name,root_path,created_at,updated_at) "
                               "SELECT id,'replacement',root_path,created_at,updated_at FROM libraries WHERE id='library'")
        connection.commit()
        assert raw_revision(connection)[0] != before["revision"][0]
        assert connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 0
        connection.execute("BEGIN")
        try:
            with pytest.raises(SearchTreeError):
                instance.capture(connection, [1, 6])
        finally:
            connection.rollback()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_wal_old_a_wins_cas_but_new_b_still_returns_its_own_snapshot(wal_catalog, monkeypatch):
    instance = IdentityCache()
    with paused_publications(monkeypatch, instance, wal_catalog, ["reader-A", "reader-B"]) as (gates, launch):
        old_pending = launch("reader-A", [1, 2])
        await_publication(gates, "reader-A")
        with writer(wal_catalog) as connection:
            connection.execute("UPDATE audio_files SET size_bytes=450 WHERE id=2")
        new_pending = launch("reader-B", [1, 2])
        await_publication(gates, "reader-B")
        older = finish_capture(gates, "reader-A", old_pending)
        newer = finish_capture(gates, "reader-B", new_pending)
        assert older["revision"] != newer["revision"]
        assert older["bytes"] != newer["bytes"]
        refreshed = capture_path(instance, wal_catalog, [1, 2])
        assert refreshed["bytes"] == newer["bytes"]
        assert capture_path(instance, wal_catalog, [2, 1])["reads"] == []


def test_concurrent_eviction_cannot_mutate_detached_results(wal_catalog, monkeypatch):
    instance = IdentityCache(max_rows=2, max_bytes=80)
    original = capture_path(instance, wal_catalog, [1, 2])["bytes"]
    detached_copy = memoryview(original).tobytes()
    with paused_publications(monkeypatch, instance, wal_catalog, ["evicted-builder"]) as (gates, launch):
        pending = launch("evicted-builder", [3, 4])
        await_publication(gates, "evicted-builder")
        winner = capture_path(instance, wal_catalog, [5, 6])
        loser = finish_capture(gates, "evicted-builder", pending)
        assert len(loser["bytes"]) == len(winner["bytes"]) == 64
        assert original == detached_copy
        assert instance.retained_rows == 2
        assert instance.retained_bytes == 80
        assert not instance._ids.flags.writeable
        assert not instance._signatures.flags.writeable
        assert capture_path(instance, wal_catalog, [6, 5])["reads"] == []

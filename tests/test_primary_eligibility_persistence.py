from contextlib import closing
import json
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import threading

import pytest

from sfx_model_kit import primary_eligibility_cache as module
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_file, add_library
from test_keyword_projection_cache import pinned


@pytest.fixture
def catalog(tmp_path):
    database = tmp_path / "app.sqlite3"
    with closing(sqlite3.connect(database)) as writer:
        writer.execute("PRAGMA synchronous=OFF")
        writer.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA foreign_keys=ON")
        add_library(writer)
        for file_id in range(1, 9):
            add_file(writer, file_id)
            writer.execute("INSERT INTO audio_details(file_id,metadata_json) VALUES(?,?)",
                           (file_id, '{"is_primary":false}' if file_id % 2 else '{}'))
        writer.commit()
        yield database, writer


def eligible(cache, database, file_ids=range(1, 9)):
    with pinned(database) as connection, cache.scope(connection) as scope:
        return cache.eligible_ids(connection, scope, file_ids)


def test_concurrent_home_and_sidebar_share_scan_without_blocking_keyword(catalog, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database, max_rows=1, selection_max_rows=10)
    entered, release, second = Event(), Event(), Event()
    original = cache._read_wide

    def scan(connection, requested):
        entered.set()
        assert release.wait(15)
        return original(connection, requested)

    def wide(started=None):
        with pinned(database) as connection, cache.scope(connection) as scope:
            if started:
                started.set()
            return cache.eligible_ids(connection, scope, [1, 2, 3], full_browse=True)

    monkeypatch.setattr(cache, "_read_wide", scan)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(wide)
        try:
            assert entered.wait(15)
            b = pool.submit(wide, second)
            assert second.wait(15)
            assert eligible(cache, database, [2]) == {2}
        finally:
            release.set()
        assert a.result() == b.result() == {2}
    assert cache.statistics["fullCatalogScans"] == 1


def test_compact_selection_outgrows_row_cache_without_rechecking_metadata(catalog):
    database, writer = catalog
    cache = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100)
    assert eligible(cache, database) == {2, 4, 6, 8}
    before = cache.statistics
    assert eligible(cache, database, reversed(range(1, 9))) == {2, 4, 6, 8}
    assert cache.statistics == before
    assert cache.retained_rows == 2
    assert cache.retained_bytes <= cache.max_bytes
    writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":false}' WHERE file_id=8")
    writer.commit()
    assert eligible(cache, database) == {2, 4, 6}


def test_previously_checked_scope_covers_multiple_subsets_but_not_new_catalog_data(catalog):
    database, writer = catalog
    cache = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100)
    assert eligible(cache, database, range(1, 8)) == {2, 4, 6}
    before = cache.statistics
    assert eligible(cache, database, [4, 3, 2]) == {2, 4}
    assert eligible(cache, database, [1, 6, 7]) == {6}
    assert eligible(cache, database, [1, 5, 7]) == set()
    assert cache.statistics == before
    assert eligible(cache, database, [7, 8]) == {8}
    assert cache.statistics["revisionRows"] > before["revisionRows"]
    assert cache.retained_bytes <= cache.max_bytes
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=3")
    writer.commit()
    assert eligible(cache, database, [3, 4]) == {3, 4}


def test_new_process_reuses_only_revision_validated_flags(catalog):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    assert eligible(cache, database) == {2, 4, 6, 8}
    code = """
import json, sqlite3, sys
from pathlib import Path
from sfx_model_kit.primary_eligibility_cache import PrimaryEligibilityCache
database = Path(sys.argv[1])
cache = PrimaryEligibilityCache(database)
with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
    connection.execute('BEGIN')
    with cache.scope(connection) as scope:
        selected = cache.eligible_ids(connection, scope, range(1, 9))
print(json.dumps({'selected': sorted(selected), 'statistics': cache.statistics}))
"""
    result = subprocess.run([sys.executable, "-c", code, str(database)], check=True,
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    observed = json.loads(result.stdout)
    assert observed["selected"] == [2, 4, 6, 8]
    assert observed["statistics"]["metadataRows"] == 0
    assert observed["statistics"]["revisionRows"] == 8
    assert cache._disk.path.is_file()


def test_restart_selection_avoids_metadata_and_invalidates_on_change(catalog):
    database, writer = catalog
    first = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100, persist_selection=True)
    assert eligible(first, database) == {2, 4, 6, 8}
    reopened = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100, persist_selection=True)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics['metadataRows'] == 0
    assert reopened.statistics['revisionRows'] == 0
    assert eligible(reopened, database, [2, 3]) == {2}
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    writer.commit()
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}


def test_restart_selection_promotes_to_bounded_ram(catalog, monkeypatch):
    database, writer = catalog
    first = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100, persist_selection=True)
    assert eligible(first, database) == {2, 4, 6, 8}
    reopened = module.PrimaryEligibilityCache(database, max_rows=2, selection_max_rows=100, persist_selection=True)
    reads = []
    original = reopened._restart.get

    def observe(binding):
        reads.append(binding)
        return original(binding)

    monkeypatch.setattr(reopened._restart, "get", observe)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert len(reads) == 1
    assert eligible(reopened, database, reversed(range(1, 9))) == {2, 4, 6, 8}
    assert len(reads) == 1
    assert 0 < reopened.retained_bytes <= reopened.max_bytes
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    writer.commit()
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}
    assert len(reads) == 2


def test_restart_selection_ram_promotion_obeys_zero_memory_budget(catalog):
    database, _ = catalog
    first = module.PrimaryEligibilityCache(database, persist_selection=True)
    assert eligible(first, database) == {2, 4, 6, 8}
    reopened = module.PrimaryEligibilityCache(database, max_bytes=0, selection_max_rows=100, persist_selection=True)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.retained_bytes == 0
    assert reopened._selection is None


def test_filtered_requests_accumulate_bounded_entries_not_a_global_selection(catalog):
    database, _ = catalog
    first = module.PrimaryEligibilityCache(database)
    assert eligible(first, database, [1, 2]) == {2}
    second = module.PrimaryEligibilityCache(database)
    assert eligible(second, database, [2, 3, 4]) == {2, 4}
    assert second.statistics["metadataRows"] == 2
    third = module.PrimaryEligibilityCache(database)
    assert eligible(third, database, [1, 2, 3, 4]) == {2, 4}
    assert third.statistics["metadataRows"] == 0
    assert eligible(third, database, [5, 6]) == {6}
    assert third.statistics["metadataRows"] == 2


@pytest.mark.parametrize("raw,expected", [
    ('{"is_primary":false}', False), ('{"is_primary":0}', False), ('{"is_primary":-0.0}', False),
    ('{"is_primary":true}', True), ('{"is_primary":null}', True), ('{"is_primary":"0"}', True),
    ('{"is_primary":0,"is_primary":1}', True), ('{"is_primary":1,"is_primary":0}', False),
    ('{"is_primary":NaN}', True), ('{"is_primary":Infinity}', True),
    ('{"is_primary":1e999}', True), ('{"is_primary":1e-999}', False),
    ('{"is_primary":[]}', True), ('{"is_primary":{}}', True),
    ('null', True), ('[]', True), ('false', True), ('0', True), ('invalid', True), ('', True),
    (None, True), (b'\xff', True), ('[' * 1200, True),
])
def test_persistence_keeps_existing_malformed_and_primary_semantics(catalog, raw, expected):
    database, writer = catalog
    if raw is None:
        writer.execute("DELETE FROM audio_details WHERE file_id=1")
    else:
        writer.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=1", (raw,))
    writer.commit()
    assert eligible(module.PrimaryEligibilityCache(database), database, [1]) == ({1} if expected else set())
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database, [1]) == ({1} if expected else set())
    assert reopened.statistics["metadataRows"] == 0


@pytest.mark.parametrize("mutation,expected", [
    ("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1", {1, 2, 4, 6, 8}),
    ("UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=2", {4, 6, 8}),
    ("DELETE FROM audio_files WHERE id=2", {4, 6, 8}),
    ("DELETE FROM audio_details WHERE file_id=1", {1, 2, 4, 6, 8}),
    ("DELETE FROM audio_details WHERE file_id=2; DELETE FROM audio_files WHERE id=1; UPDATE audio_files SET id=1 WHERE id=2", {1, 4, 6, 8}),
])
def test_changed_catalog_never_reuses_stale_flags(catalog, mutation, expected):
    database, writer = catalog
    eligible(module.PrimaryEligibilityCache(database), database)
    writer.executescript(mutation)
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == expected
    assert reopened.statistics["metadataRows"] > 0


def test_new_ids_do_not_inherit_old_complete_selection(catalog):
    database, writer = catalog
    eligible(module.PrimaryEligibilityCache(database), database)
    add_file(writer, 9)
    writer.commit()
    assert eligible(module.PrimaryEligibilityCache(database), database, range(1, 10)) == {2, 4, 6, 8, 9}


def test_own_transaction_rollback_does_not_publish_uncommitted_flags(catalog):
    database, writer = catalog
    first = module.PrimaryEligibilityCache(database)
    eligible(first, database)
    before = first._disk.path.read_bytes()
    writer.execute("BEGIN")
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    pending = module.PrimaryEligibilityCache(database)
    with pending.scope(writer) as scope:
        assert pending.eligible_ids(writer, scope, [1]) == {1}
    assert first._disk.path.read_bytes() == before
    writer.rollback()
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 0


@pytest.mark.parametrize("mutation", [
    "DROP TRIGGER catalog_keyword_details_update",
    "DROP TRIGGER catalog_search_details_update",
    "DELETE FROM schema_migrations WHERE version=8",
    "INSERT INTO schema_migrations VALUES(9,'future')",
])
def test_untrusted_schema_does_not_load_or_publish_sidecar(catalog, mutation):
    database, writer = catalog
    first = module.PrimaryEligibilityCache(database)
    eligible(first, database)
    before = first._disk.path.read_bytes()
    writer.executescript(mutation + "; UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database, [1]) == {1}
    assert reopened.statistics["metadataRows"] == 1
    assert first._disk.path.read_bytes() == before


@pytest.mark.parametrize("damage", ["truncated", "checksum", "oversized", "directory"])
def test_corrupt_or_unusable_sidecar_falls_back_to_real_metadata(catalog, damage):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    eligible(cache, database)
    path = cache._disk.path
    if damage == "truncated":
        path.write_bytes(path.read_bytes()[:50])
    elif damage == "checksum":
        contents = bytearray(path.read_bytes())
        contents[-1] ^= 1
        path.write_bytes(contents)
    elif damage == "oversized":
        with path.open("wb") as stream:
            stream.truncate(32 * 1024 * 1024)
    else:
        path.unlink()
        path.mkdir()
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 8


@pytest.mark.parametrize("max_rows,max_bytes", [(0, 4096), (8, 0), (2, 100000), (8, 900)])
def test_persisted_entries_obey_the_same_capacity_on_reopen(catalog, max_rows, max_bytes):
    database, _ = catalog
    first = module.PrimaryEligibilityCache(database, max_rows=max_rows, max_bytes=max_bytes)
    assert eligible(first, database) == {2, 4, 6, 8}
    reopened = module.PrimaryEligibilityCache(database, max_rows=max_rows, max_bytes=max_bytes)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.retained_rows <= max_rows
    assert reopened.retained_bytes <= max_bytes
    if reopened._disk.path.exists():
        assert reopened._disk.path.stat().st_size <= max_bytes


def test_copied_sidecar_cannot_cross_database_identity(catalog, tmp_path):
    database, writer = catalog
    first = module.PrimaryEligibilityCache(database)
    eligible(first, database)
    other = tmp_path / "other" / "app.sqlite3"
    other.parent.mkdir()
    with closing(sqlite3.connect(other)) as destination:
        writer.backup(destination)
    reopened = module.PrimaryEligibilityCache(other)
    reopened._disk.path.parent.mkdir(parents=True)
    shutil.copyfile(first._disk.path, reopened._disk.path)
    assert eligible(reopened, other) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 8


@pytest.mark.parametrize("action", ["clear", "close", "cancel"])
def test_interrupted_full_build_does_not_publish_sidecar(catalog, monkeypatch, action):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    context = RequestContext()
    original = module.primary_eligible

    def interrupt(raw):
        if action == "cancel":
            context.cancel()
        else:
            getattr(cache, action)()
        return original(raw)

    monkeypatch.setattr(module, "primary_eligible", interrupt)
    with request_context(context):
        if action == "cancel":
            with pytest.raises(RequestCancelled):
                eligible(cache, database)
        else:
            assert eligible(cache, database) == {2, 4, 6, 8}
    assert not cache._disk.path.exists()


def test_old_snapshot_cannot_replace_newer_process_publication(catalog, monkeypatch):
    database, writer = catalog
    old_cache = module.PrimaryEligibilityCache(database)
    original = module.primary_eligible
    published = []

    def publish_newer(raw):
        monkeypatch.setattr(module, "primary_eligible", original)
        writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
        writer.commit()
        newer = module.PrimaryEligibilityCache(database)
        assert eligible(newer, database) == {1, 2, 4, 6, 8}
        published.append(newer._disk.path.read_bytes())
        return original(raw)

    monkeypatch.setattr(module, "primary_eligible", publish_newer)
    assert eligible(old_cache, database) == {2, 4, 6, 8}
    assert old_cache._disk.path.read_bytes() == published[0]
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 0


def test_per_file_revision_is_rechecked_even_if_global_token_is_restored(catalog):
    database, writer = catalog
    eligible(module.PrimaryEligibilityCache(database), database)
    old = writer.execute("SELECT revision FROM catalog_search_revisions").fetchone()[0]
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    writer.execute("UPDATE catalog_search_revisions SET revision=?", (old,))
    writer.commit()
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 1


@pytest.mark.parametrize("damage", ["flag", "duplicate", "zero", "negative", "trailing", "policy"])
def test_rechecksummed_invalid_content_is_rejected(catalog, damage):
    from sfx_model_kit.primary_eligibility_store import PREFIX, RECORD

    database, _ = catalog
    first = module.PrimaryEligibilityCache(database)
    eligible(first, database)
    body = bytearray(first._disk.path.read_bytes()[:-32])
    header_size = PREFIX.unpack_from(body)[1]
    start = PREFIX.size + header_size
    if damage == "flag":
        body[start + RECORD.size - 1] = 2
    elif damage == "duplicate":
        body[start + RECORD.size:start + 2 * RECORD.size] = body[start:start + RECORD.size]
    elif damage in ("zero", "negative"):
        file_id, revision, flag = RECORD.unpack_from(body, start)
        RECORD.pack_into(body, start, 0 if damage == "zero" else -1, revision, flag)
    elif damage == "trailing":
        body.extend(b"x")
    else:
        body = body.replace(b"primary-eligible-json-v1", b"primary-eligible-json-v9")
    first._disk.path.write_bytes(body + hashlib.sha256(body).digest())
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 8


@pytest.mark.parametrize("action", ["cancel", "clear", "close"])
def test_atomic_publication_rechecks_cancellation_and_owner_after_file_write(catalog, monkeypatch, action):
    from sfx_model_kit import primary_eligibility_store as store

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    context = RequestContext()
    original = store.os.fsync

    def interrupt(descriptor):
        original(descriptor)
        context.cancel() if action == "cancel" else getattr(cache, action)()

    monkeypatch.setattr(store.os, "fsync", interrupt)
    with request_context(context):
        if action == "cancel":
            with pytest.raises(RequestCancelled):
                eligible(cache, database)
        else:
            assert eligible(cache, database) == {2, 4, 6, 8}
    assert not cache._disk.path.exists()
    assert not list(cache._disk.directory.glob("*.tmp"))
    assert not context.committed


def test_derived_cache_publication_does_not_commit_the_enclosing_search(catalog):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    context = RequestContext()
    context.start()
    with request_context(context):
        assert eligible(cache, database) == {2, 4, 6, 8}
        assert cache._disk.path.exists()
        assert not context.committed
        assert context.cancel() == "requested"


def test_cache_write_failure_does_not_fail_the_catalog_request(catalog, monkeypatch):
    from sfx_model_kit import primary_eligibility_store as store

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)

    def denied(*args, **kwargs):
        raise PermissionError("Cache publication denied")

    monkeypatch.setattr(store.os, "replace", denied)
    assert eligible(cache, database) == {2, 4, 6, 8}
    assert not cache._disk.path.exists()
    assert not list(cache._disk.directory.glob("*.tmp"))


@pytest.mark.parametrize("action", ["clear", "close"])
def test_retired_cache_does_not_admit_a_delayed_disk_load(catalog, monkeypatch, action):
    database, _ = catalog
    eligible(module.PrimaryEligibilityCache(database), database)
    cache = module.PrimaryEligibilityCache(database)
    original = cache._disk.load

    def retired(binding):
        result = original(binding)
        getattr(cache, action)()
        return result

    monkeypatch.setattr(cache._disk, "load", retired)
    assert eligible(cache, database) == {2, 4, 6, 8}
    assert cache.retained_rows == 0


def test_constructor_does_not_create_a_cache_directory(catalog):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    assert not cache._disk.directory.exists()


def test_replaced_database_at_same_path_is_not_the_cached_file(catalog):
    database, writer = catalog
    cache = module.PrimaryEligibilityCache(database)
    eligible(cache, database)
    replacement = database.with_name("replacement.sqlite3")
    with closing(sqlite3.connect(replacement)) as destination:
        writer.backup(destination)
    writer.close()
    replacement.replace(database)
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 8


@pytest.mark.parametrize("mutation", [
    "DELETE FROM catalog_keyword_revisions WHERE file_id=1",
    "PRAGMA ignore_check_constraints=ON; UPDATE catalog_keyword_revisions SET revision=x'01' WHERE file_id=1",
])
def test_missing_or_malformed_file_revision_never_uses_persisted_flag(catalog, mutation):
    database, writer = catalog
    eligible(module.PrimaryEligibilityCache(database), database)
    old = writer.execute("SELECT revision FROM catalog_search_revisions").fetchone()[0]
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    writer.commit()
    writer.executescript(mutation)
    writer.execute("UPDATE catalog_search_revisions SET revision=?", (old,))
    writer.commit()
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 1


def test_cancellation_while_loading_preserves_last_complete_file(catalog, monkeypatch):
    from sfx_model_kit import primary_eligibility_store as store

    database, _ = catalog
    first = module.PrimaryEligibilityCache(database)
    eligible(first, database)
    before = first._disk.path.read_bytes()
    context = RequestContext()
    original = store.checkpoint
    calls = []

    def cancel_load():
        calls.append(1)
        if len(calls) == 2:
            context.cancel()
        original()

    monkeypatch.setattr(store, "checkpoint", cancel_load)
    with request_context(context), pytest.raises(RequestCancelled):
        eligible(module.PrimaryEligibilityCache(database), database)
    assert first._disk.path.read_bytes() == before


def test_busy_publication_lock_is_nonblocking_and_does_not_affect_results(catalog):
    from sfx_model_kit.primary_eligibility_store import _publication_lock

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    cache._disk.directory.mkdir()
    with _publication_lock(cache._disk.lock_path) as acquired:
        assert acquired
        assert eligible(cache, database) == {2, 4, 6, 8}
        assert not cache._disk.path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows drive boundary")
def test_network_store_performs_no_io(monkeypatch):
    from sfx_model_kit.primary_eligibility_store import PrimaryEligibilityStore

    def forbidden(*args, **kwargs):
        pytest.fail("Network persistence must not touch the filesystem")

    for root in (r"\\server\share\profile", r"\\other\share\profile"):
        store = PrimaryEligibilityStore(Path(root) / "app.sqlite3", 8, 4096)
        with monkeypatch.context() as guarded:
            guarded.setattr(Path, "resolve", forbidden)
            guarded.setattr(Path, "open", forbidden)
            guarded.setattr(Path, "mkdir", forbidden)
            assert store.load({}) == (None, None)
            assert store.publish({}, {1: None}, None, lambda: True) == (False, None)


@pytest.mark.parametrize("operation", ["_encode", "_current_binding", "fsync"])
def test_publication_heavy_io_does_not_hold_shared_cache_lock(catalog, monkeypatch, operation):
    from sfx_model_kit import primary_eligibility_store as store

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    target = store.os if operation == "fsync" else cache._disk
    original = getattr(target, operation)
    observations = []

    def observed(*arguments, **keywords):
        def acquire_from_other_thread():
            acquired = cache._lock.acquire(blocking=False)
            observations.append(acquired)
            if acquired:
                cache._lock.release()

        observer = threading.Thread(target=acquire_from_other_thread)
        observer.start()
        observer.join(2)
        assert not observer.is_alive()
        return original(*arguments, **keywords)

    monkeypatch.setattr(target, operation, observed)
    assert eligible(cache, database) == {2, 4, 6, 8}
    assert observations and all(observations)


@pytest.mark.parametrize("action", ["clear", "close"])
def test_other_thread_can_retire_cache_during_fsync_without_publication(catalog, monkeypatch, action):
    from sfx_model_kit import primary_eligibility_store as store

    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    original = store.os.fsync
    finished = threading.Event()
    workers = []
    retired_during_io = []

    def interrupt(descriptor):
        original(descriptor)

        def retire():
            getattr(cache, action)()
            finished.set()

        worker = threading.Thread(target=retire)
        workers.append(worker)
        worker.start()
        retired_during_io.append(finished.wait(1))

    monkeypatch.setattr(store.os, "fsync", interrupt)
    try:
        assert eligible(cache, database) == {2, 4, 6, 8}
    finally:
        for worker in workers:
            worker.join(2)
            assert not worker.is_alive()
    assert retired_during_io == [True]
    assert not cache._disk.path.exists()
    assert not list(cache._disk.directory.glob("*.tmp"))


def test_newer_request_publishes_while_old_snapshot_is_being_encoded(catalog, monkeypatch):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    original = cache._disk._encode
    completed = threading.Event()
    results = []
    failures = []
    workers = []
    observations = []

    def publish_newer():
        try:
            with closing(sqlite3.connect(database)) as writer, writer:
                writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
            results.append(eligible(cache, database))
        except BaseException as error:
            failures.append(error)
        finally:
            completed.set()

    def interleave(binding, entries):
        monkeypatch.setattr(cache._disk, "_encode", original)
        snapshot = dict(entries)
        payload = original(binding, entries)
        worker = threading.Thread(target=publish_newer)
        workers.append(worker)
        worker.start()
        observations.append(completed.wait(2))
        observations.append(entries == snapshot)
        return payload

    monkeypatch.setattr(cache._disk, "_encode", interleave)
    try:
        assert eligible(cache, database) == {2, 4, 6, 8}
    finally:
        for worker in workers:
            worker.join(3)
            assert not worker.is_alive()
    assert not failures
    assert observations == [True, True]
    assert results == [{1, 2, 4, 6, 8}]
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {1, 2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 0


def test_identical_cached_request_does_not_retire_inflight_publication(catalog, monkeypatch):
    database, _ = catalog
    cache = module.PrimaryEligibilityCache(database)
    original = cache._disk._encode
    results = []
    failures = []
    workers = []

    def repeated():
        try:
            results.append(eligible(cache, database))
        except BaseException as error:
            failures.append(error)

    def interleave(binding, entries):
        monkeypatch.setattr(cache._disk, "_encode", original)
        worker = threading.Thread(target=repeated)
        workers.append(worker)
        worker.start()
        worker.join(2)
        assert not worker.is_alive()
        return original(binding, entries)

    monkeypatch.setattr(cache._disk, "_encode", interleave)
    try:
        assert eligible(cache, database) == {2, 4, 6, 8}
    finally:
        for worker in workers:
            worker.join(3)
            assert not worker.is_alive()
    assert not failures
    assert results == [{2, 4, 6, 8}]
    assert cache._disk.path.is_file()
    reopened = module.PrimaryEligibilityCache(database)
    assert eligible(reopened, database) == {2, 4, 6, 8}
    assert reopened.statistics["metadataRows"] == 0

import importlib
import sqlite3
from contextlib import contextmanager
from uuid import uuid4

import numpy as np
import pytest

from sfx_model_kit.search_tree import capture_signatures
from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_file, add_library


@contextmanager
def database():
    connection = sqlite3.connect(":memory:")
    connection.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA)
    add_library(connection)
    add_library(connection, "second")
    for file_id in range(1, 7):
        add_file(connection, file_id)
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def revision(connection):
    return connection.execute("SELECT revision FROM catalog_identity_revisions WHERE id=1").fetchone()[0]


def cache(**options):
    module = importlib.import_module("sfx_model_kit.search_tree")
    factory = getattr(module, "IdentityCache", None)
    assert factory is not None, "Complete search identity capture needs a bounded reusable cache"
    return factory(**options)


def capture(instance, connection, ids):
    connection.execute("BEGIN")
    try:
        expected = capture_signatures(connection, ids)
        observed = instance.capture(connection, iter(ids))
        assert observed == expected
        return observed
    finally:
        connection.rollback()


def identity_reads(statements):
    return [statement for statement in statements if statement.startswith("SELECT id,library_id,path,size_bytes,modified_ns")]


def test_large_identity_lookup_sorts_probes_then_restores_original_order(monkeypatch):
    import sfx_model_kit.search_identity as module
    original = module.np.searchsorted
    probes = []
    def observe(values, requested, *args, **kwargs):
        probes.append(np.asarray(requested).copy())
        return original(values, requested, *args, **kwargs)
    with database() as connection:
        instance = cache()
        capture(instance, connection, [1, 2, 3, 4, 5, 6])
        requested = [6, 1, 4, 2, 5, 3] * 1500
        monkeypatch.setattr(module.np, 'searchsorted', observe)
        capture(instance, connection, requested)
    assert probes and all(np.all(values[1:] >= values[:-1]) for values in probes)


def test_current_schema_has_transactional_identity_revision():
    with database() as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 8
        token = revision(connection)
        assert type(token) is bytes and len(token) == 16


def test_repeated_and_reordered_capture_skips_member_reads():
    instance = cache()
    with database() as connection:
        first = capture(instance, connection, [1, 2, 3, 4, 5, 6])
        connection.execute("BEGIN")
        statements = []
        connection.set_trace_callback(statements.append)
        assert instance.capture(connection, [6, 2, 1, 6]) == b"".join(first[(file_id - 1) * 32:file_id * 32] for file_id in [6, 2, 1, 6])
        assert identity_reads(statements) == []
        connection.rollback()


def test_partial_scope_fetches_only_missing_members():
    instance = cache()
    with database() as connection:
        capture(instance, connection, [1, 2])
        connection.execute("BEGIN")
        statements = []
        connection.set_trace_callback(statements.append)
        observed = instance.capture(connection, [2, 3, 4])
        reads = identity_reads(statements)
        assert len(reads) == 1 and "IN (3,4)" in reads[0]
        connection.set_trace_callback(None)
        assert observed == capture_signatures(connection, [2, 3, 4])
        connection.rollback()


@pytest.mark.parametrize("assignment", ["id=20", "library_id='second'", "path='/changed.wav'", "size_bytes=999", "modified_ns=99"])
def test_identity_updates_invalidate_same_count_cache(assignment):
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        before = revision(connection)
        connection.execute("UPDATE audio_files SET " + assignment + " WHERE id=1")
        connection.commit()
        assert revision(connection) != before
        changed = capture(instance, connection, [20 if assignment.startswith("id=") else 1])
        assert changed != original


def test_metadata_and_noop_identity_updates_do_not_invalidate():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        before = revision(connection)
        connection.execute("UPDATE audio_files SET file_name='renamed.wav',available=0,size_bytes=size_bytes WHERE id=1")
        connection.commit()
        assert revision(connection) == before
        connection.execute("BEGIN")
        statements = []
        connection.set_trace_callback(statements.append)
        assert instance.capture(connection, [1]) == original
        assert identity_reads(statements) == []
        connection.rollback()


def test_rolled_back_cached_write_cannot_alias_later_mutation():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        connection.execute("BEGIN")
        connection.execute("UPDATE audio_files SET size_bytes=101 WHERE id=1")
        rolled_token = revision(connection)
        rolled = instance.capture(connection, [1])
        connection.rollback()
        assert capture(instance, connection, [1]) == original
        connection.execute("UPDATE audio_files SET size_bytes=102 WHERE id=1")
        connection.commit()
        assert revision(connection) != rolled_token
        assert capture(instance, connection, [1]) != rolled


@pytest.mark.parametrize("mutation", ["DROP TRIGGER catalog_identity_update", "DELETE FROM catalog_identity_revisions", "UPDATE catalog_identity_revisions SET revision=x'01'"])
def test_untrusted_revision_or_trigger_falls_back_to_real_members(mutation):
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        connection.execute(mutation)
        connection.execute("UPDATE audio_files SET size_bytes=500 WHERE id=1")
        connection.commit()
        assert capture(instance, connection, [1]) != original


def test_oversized_scope_is_complete_and_retained_cache_is_bounded():
    instance = cache(max_rows=3)
    with database() as connection:
        original = capture(instance, connection, [1, 2])
        assert len(capture(instance, connection, [1, 2, 3, 4, 5, 6])) == 6 * 32
        assert instance.retained_rows <= 3
        assert original == capture(instance, connection, [1, 2])
        instance.clear()
        assert instance.retained_rows == 0


def test_capture_requires_a_pinned_transaction():
    instance = cache()
    with database() as connection:
        with pytest.raises(ValueError, match="transaction|事务"):
            instance.capture(connection, [1])


def test_numpy_members_are_supported_and_empty_scope_remains_empty():
    instance = cache()
    with database() as connection:
        connection.execute("BEGIN")
        assert instance.capture(connection, np.array([], dtype=np.int64)) == b""
        assert instance.capture(connection, np.array([3, 1], dtype=np.int64)) == capture_signatures(connection, [3, 1])
        connection.rollback()


@pytest.fixture
def local_service(tmp_path):
    from sfx_model_kit.desktop_service import DesktopService

    with database() as source:
        destination = sqlite3.connect(tmp_path / "app.sqlite3")
        try:
            source.backup(destination)
        finally:
            destination.close()
    service = DesktopService(tmp_path, tmp_path / "empty-models")
    try:
        yield service
    finally:
        service.close()


def test_service_reuses_capture_for_query_page_save_and_restore(local_service, monkeypatch):
    from sfx_model_kit import desktop_service, search_tree

    first = local_service.search(query="", mode="keyword", limit=1)
    node_id = str(uuid4())
    reads = []
    original = search_tree.catalog_read

    @contextmanager
    def observed(path):
        with original(path) as connection:
            connection.set_trace_callback(reads.append)
            yield connection

    monkeypatch.setattr(search_tree, "catalog_read", observed)
    monkeypatch.setattr(desktop_service, "catalog_read", observed)
    local_service.search(query="", mode="keyword", limit=1)
    local_service.search(session_id=first["sessionId"], offset=3, limit=1)
    local_service.save_search_node(node_id, first["sessionId"])
    restored = local_service.search(tree_node_id=node_id, limit=1)
    assert restored["total"] == 6
    assert identity_reads(reads) == []


def test_cached_service_rejects_changed_offpage_member(local_service):
    response = local_service.search(query="", mode="keyword", limit=1)
    with sqlite3.connect(local_service.database) as connection:
        connection.execute("UPDATE audio_files SET size_bytes=12345 WHERE id=6")
    with pytest.raises(ValueError, match="身份|变化"):
        local_service.save_search_node(str(uuid4()), response["sessionId"])


def test_replace_insert_rotates_revision_with_recursive_triggers_disabled():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        before = revision(connection)
        connection.execute("PRAGMA recursive_triggers=OFF")
        connection.execute("INSERT OR REPLACE INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) "
                           "SELECT id,library_id,path,file_name,stem,extension,parent_path,size_bytes+1,modified_ns,created_at FROM audio_files WHERE id=1")
        connection.commit()
        assert revision(connection) != before
        assert capture(instance, connection, [1]) != original


def test_wal_cache_uses_the_reader_snapshot_not_latest_writer(tmp_path):
    path = tmp_path / "wal.sqlite3"
    with database() as source:
        with sqlite3.connect(path) as destination:
            source.backup(destination)
    reader = sqlite3.connect(path)
    writer = sqlite3.connect(path)
    instance = cache()
    try:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("BEGIN")
        original = instance.capture(reader, [1])
        writer.execute("UPDATE audio_files SET size_bytes=123 WHERE id=1")
        writer.commit()
        assert instance.capture(reader, [1]) == original
        reader.rollback()
        assert capture(instance, reader, [1]) != original
    finally:
        reader.close()
        writer.close()


def test_replaced_trigger_with_same_name_cannot_authorize_cached_identity():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        connection.execute("DROP TRIGGER catalog_identity_update")
        connection.execute("CREATE TRIGGER catalog_identity_update AFTER UPDATE ON audio_files BEGIN SELECT 1; END")
        connection.execute("UPDATE audio_files SET size_bytes=555 WHERE id=1")
        connection.commit()
        assert capture(instance, connection, [1]) != original


def test_cancellation_after_uncached_read_does_not_publish(monkeypatch):
    from sfx_model_kit import search_tree
    from sfx_model_kit.request_context import RequestContext, RequestCancelled, request_context

    instance = cache()
    context = RequestContext()
    original = search_tree.capture_signatures

    def cancelled(connection, file_ids):
        result = original(connection, file_ids)
        context.cancel()
        return result

    monkeypatch.setattr(search_tree, "capture_signatures", cancelled)
    with database() as connection, request_context(context):
        connection.execute("BEGIN")
        with pytest.raises(RequestCancelled):
            instance.capture(connection, [1, 2])
        assert instance.retained_rows == 0
        connection.rollback()


@pytest.mark.parametrize("alias", ["rowid", "_rowid_", "oid"])
def test_rowid_alias_update_invalidates_offpage_members(alias):
    instance = cache()
    with database() as connection:
        capture(instance, connection, [1, 6])
        connection.execute(f"UPDATE audio_files SET {alias}=99 WHERE id=6")
        connection.commit()
        connection.execute("BEGIN")
        with pytest.raises(ValueError, match="删除|身份"):
            instance.capture(connection, [1, 6])
        connection.rollback()


def test_drop_mutate_recreate_cannot_reuse_same_token_and_ddl():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        token = revision(connection)
        definition = connection.execute("SELECT sql FROM sqlite_schema WHERE name='catalog_identity_update'").fetchone()[0]
        connection.execute("DROP TRIGGER catalog_identity_update")
        connection.execute("UPDATE audio_files SET modified_ns=777 WHERE id=1")
        connection.execute(definition)
        connection.commit()
        assert revision(connection) == token
        assert capture(instance, connection, [1]) != original


def test_observed_invalid_token_retires_previous_cache_before_repair():
    instance = cache()
    with database() as connection:
        original = capture(instance, connection, [1])
        token = revision(connection)
        connection.execute("UPDATE catalog_identity_revisions SET revision=x'01'")
        connection.commit()
        capture(instance, connection, [1])
        assert instance.retained_rows == 0
        connection.execute("UPDATE audio_files SET size_bytes=888 WHERE id=1")
        connection.execute("UPDATE catalog_identity_revisions SET revision=?", (token,))
        connection.commit()
        assert capture(instance, connection, [1]) != original


def test_clear_during_initial_capture_prevents_late_publication(monkeypatch):
    from sfx_model_kit import search_tree

    instance = cache()
    original = search_tree.capture_signatures

    def cleared(connection, file_ids):
        result = original(connection, file_ids)
        instance.clear()
        return result

    monkeypatch.setattr(search_tree, "capture_signatures", cleared)
    with database() as connection:
        assert len(capture(instance, connection, [1, 2])) == 64
        assert instance.retained_rows == 0


@pytest.mark.parametrize("mutation", [
    "DELETE FROM schema_migrations WHERE version=6",
    "UPDATE schema_migrations SET applied_at='' WHERE version=6",
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "PRAGMA ignore_check_constraints=ON; INSERT INTO catalog_identity_revisions(id) VALUES(2)",
])
def test_partial_or_unsupported_migration_does_not_authorize_cache(mutation):
    instance = cache()
    with database() as connection:
        capture(instance, connection, [1])
        connection.executescript(mutation)
        capture(instance, connection, [1])
        assert instance.retained_rows == 0


@pytest.mark.parametrize("version", [6, 7, 8])
def test_supported_history_reuses_identity_across_projection_updates(version):
    instance = cache()
    with database() as connection:
        if version < 8:
            connection.execute("DELETE FROM schema_migrations WHERE version>?", (version,))
            connection.commit()
        first = capture(instance, connection, [1, 2, 3])
        token = revision(connection)
        connection.execute("UPDATE audio_files SET file_name='changed.wav' WHERE id=1")
        connection.commit()
        assert revision(connection) == token
        statements = []
        connection.set_trace_callback(statements.append)
        connection.execute("BEGIN")
        try:
            assert instance.capture(connection, [1, 2, 3]) == first
            assert identity_reads(statements) == []
        finally:
            connection.rollback()

import importlib
import json
import sqlite3

import pytest

from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_keyword_projection_cache import catalog, pinned


def new_cache(database, **options):
    return importlib.import_module("sfx_model_kit.primary_eligibility_cache").PrimaryEligibilityCache(database, **options)


def eligible(cache, database, file_ids):
    with pinned(database) as connection, cache.scope(connection) as scope:
        return cache.eligible_ids(connection, scope, file_ids)


@pytest.mark.parametrize("raw,expected", [
    ('{"is_primary":false}', False), ('{"is_primary":0}', False), ('{"is_primary":0.0}', False),
    ('{"is_primary":true}', True), ('{"is_primary":1}', True), ('{"is_primary":null}', True),
    ('{"is_primary":"0"}', True), ('{"is_primary":"false"}', True), ('{"is_primary":[]}', True),
    ('{"nested":{"is_primary":0}}', True), ('{"vector_state":0}', True),
    ("{}", True), ("null", True), ("[]", True), ("false", True), ("0", True), ("invalid", True), ("", True),
])
def test_only_explicit_secondary_is_ineligible(catalog, raw, expected):
    _, database, writer = catalog
    writer.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=1", (raw,))
    writer.commit()
    cache = new_cache(database)
    assert eligible(cache, database, [1]) == ({1} if expected else set())


def test_no_details_and_null_metadata_remain_eligible(catalog):
    _, database, writer = catalog
    writer.execute("DELETE FROM audio_details WHERE file_id=1")
    writer.execute("UPDATE audio_details SET metadata_json=NULL WHERE file_id=2")
    writer.commit()
    assert eligible(new_cache(database), database, [1, 2]) == {1, 2}


def test_revisions_reuse_only_boolean_and_only_changed_file_reads_metadata(catalog):
    _, database, writer = catalog
    huge = json.dumps({"unrelated": "中文 metadata " * 10000, "is_primary": 0})
    writer.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=1", (huge,))
    writer.commit()
    cache = new_cache(database)
    assert eligible(cache, database, [1, 2, 3]) == {2, 3}
    assert cache.retained_bytes < 4096
    assert eligible(cache, database, [1, 2, 3]) == {2, 3}
    assert cache.statistics["metadataRows"] == 3
    writer.execute("UPDATE audio_details SET metadata_json='{}' WHERE file_id=1")
    writer.commit()
    assert eligible(cache, database, [1, 2, 3]) == {1, 2, 3}
    assert cache.statistics["metadataRows"] == 4


def test_same_scope_own_writes_and_rollback_cannot_reuse_uncommitted_flag(catalog):
    _, database, writer = catalog
    cache = new_cache(database)
    assert eligible(cache, database, [1]) == {1}
    writer.execute("BEGIN")
    with cache.scope(writer) as scope:
        assert cache.eligible_ids(writer, scope, [1]) == {1}
        writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1")
        assert cache.eligible_ids(writer, scope, [1]) == set()
        writer.execute("DELETE FROM audio_details WHERE file_id=1")
        assert cache.eligible_ids(writer, scope, [1]) == {1}
        writer.execute("INSERT INTO audio_details(file_id,metadata_json) VALUES(1,'{\"is_primary\":false}')")
        assert cache.eligible_ids(writer, scope, [1]) == set()
    writer.rollback()
    assert eligible(cache, database, [1]) == {1}


def test_pinned_old_and_new_reader_flags_never_mix(catalog):
    _, database, writer = catalog
    cache = new_cache(database)
    with pinned(database) as old, cache.scope(old) as scope:
        writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":false}' WHERE file_id=1")
        writer.commit()
        assert eligible(cache, database, [1]) == set()
        assert cache.eligible_ids(old, scope, [1]) == {1}
    assert eligible(cache, database, [1]) == set()


@pytest.mark.parametrize("mutation", [
    "DELETE FROM catalog_keyword_revisions WHERE file_id=1",
    "PRAGMA ignore_check_constraints=ON; UPDATE catalog_keyword_revisions SET revision=x'01' WHERE file_id=1",
    "DROP TRIGGER catalog_keyword_details_update; UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1",
    "DROP TRIGGER catalog_keyword_details_update; CREATE TRIGGER catalog_keyword_details_update AFTER UPDATE ON audio_details BEGIN SELECT 1; END; UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1",
    "DELETE FROM schema_migrations WHERE version=7",
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "UPDATE schema_migrations SET applied_at='' WHERE version=7",
])
def test_untrusted_or_missing_revision_falls_back_without_repair(catalog, mutation):
    _, database, writer = catalog
    cache = new_cache(database)
    eligible(cache, database, [1])
    writer.executescript(mutation)
    history = list(writer.execute("SELECT * FROM schema_migrations"))
    before = {path.name: path.read_bytes() for path in (database, database.with_name(database.name + "-wal")) if path.exists()}
    expected = set() if "is_primary" in mutation else {1}
    assert eligible(cache, database, [1]) == expected
    assert eligible(cache, database, [1]) == expected
    assert cache.statistics["metadataRows"] == 3
    assert before == {path.name: path.read_bytes() for path in (database, database.with_name(database.name + "-wal")) if path.exists()}
    assert list(writer.execute("SELECT * FROM schema_migrations")) == history


def test_missing_schema7_uses_read_only_uncached_metadata(catalog):
    module, database, writer = catalog
    cache = new_cache(database)
    eligible(cache, database, [1, 2])
    for name in module.OBJECT_NAMES[1:]:
        writer.execute(f"DROP TRIGGER {name}")
    writer.execute("DROP TABLE catalog_keyword_revisions")
    writer.execute("DELETE FROM schema_migrations WHERE version>=7")
    writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1")
    writer.commit()
    assert eligible(cache, database, [1, 2]) == {2}
    assert cache.retained_rows == 0
    assert writer.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 6


@pytest.mark.parametrize("table", ["audio_files", "audio_details", "catalog_keyword_revisions", "schema_migrations"])
def test_temp_shadow_cannot_supply_eligibility(catalog, table):
    _, database, writer = catalog
    cache = new_cache(database)
    writer.execute(f"CREATE TEMP TABLE {table}(fake TEXT)")
    writer.execute("BEGIN")
    with cache.scope(writer) as scope:
        assert not scope.trusted
        assert cache.eligible_ids(writer, scope, [1]) == {1}
    writer.rollback()
    assert cache.retained_rows == 0


@pytest.mark.parametrize("maximum_rows,maximum_bytes", [(0, 4096), (8, 0), (2, 100000), (8, 900)])
def test_bounded_cache_keeps_complete_results_without_eviction_churn(catalog, maximum_rows, maximum_bytes):
    _, database, _ = catalog
    cache = new_cache(database, max_rows=maximum_rows, max_bytes=maximum_bytes)
    assert eligible(cache, database, range(1, 9)) == set(range(1, 9))
    retained = cache.retained_rows
    before = cache.statistics["metadataRows"]
    assert eligible(cache, database, range(1, 9)) == set(range(1, 9))
    assert cache.statistics["metadataRows"] - before == 8 - retained
    assert cache.retained_rows <= maximum_rows and cache.retained_bytes <= maximum_bytes


@pytest.mark.parametrize("value", [-1, True, "100", 1.5])
def test_invalid_capacity_rejected(catalog, value):
    _, database, _ = catalog
    with pytest.raises(ValueError):
        new_cache(database, max_rows=value)
    with pytest.raises(ValueError):
        new_cache(database, max_bytes=value)


def test_scope_enforces_pinned_catalog_owner_and_lifetime(catalog, tmp_path):
    _, database, writer = catalog
    cache = new_cache(database)
    with pytest.raises(ValueError):
        with cache.scope(writer):
            pass
    with pinned(database) as connection:
        with cache.scope(connection) as scope:
            assert cache.eligible_ids(connection, scope, [1]) == {1}
            with pytest.raises(ValueError):
                new_cache(database).eligible_ids(connection, scope, [1])
        with pytest.raises(ValueError):
            cache.eligible_ids(connection, scope, [1])
    with sqlite3.connect(tmp_path / "other.sqlite3") as other:
        other.execute("BEGIN")
        with pytest.raises(ValueError):
            with cache.scope(other):
                pass


@pytest.mark.parametrize("action", ["clear", "close", "cancel"])
def test_interrupted_build_never_publishes_partial_or_retired_entries(catalog, monkeypatch, action):
    _, database, _ = catalog
    module = importlib.import_module("sfx_model_kit.primary_eligibility_cache")
    cache = new_cache(database)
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
                eligible(cache, database, [1, 2])
        else:
            assert eligible(cache, database, [1, 2]) == {1, 2}
    assert cache.retained_rows == 0
    if action == "close":
        monkeypatch.setattr(module, "primary_eligible", original)
        cache.clear()
        assert eligible(cache, database, [1]) == {1}
        assert cache.retained_rows == 0


def test_interleaved_old_builder_does_not_overwrite_new_publication(catalog, monkeypatch):
    _, database, writer = catalog
    module = importlib.import_module("sfx_model_kit.primary_eligibility_cache")
    cache = new_cache(database)
    original = module.primary_eligible

    def publish_newer(raw):
        monkeypatch.setattr(module, "primary_eligible", original)
        writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1")
        writer.commit()
        assert eligible(cache, database, [1]) == set()
        return original(raw)

    monkeypatch.setattr(module, "primary_eligible", publish_newer)
    assert eligible(cache, database, [1]) == {1}
    before = cache.statistics["metadataRows"]
    assert eligible(cache, database, [1]) == set()
    assert cache.statistics["metadataRows"] == before


def test_rowid_replace_and_delete_reinsert_retire_old_eligibility(catalog):
    _, database, writer = catalog
    cache = new_cache(database)
    writer.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":0}' WHERE file_id=1")
    writer.commit()
    assert eligible(cache, database, [1]) == set()
    writer.execute("INSERT OR REPLACE INTO audio_details(file_id,metadata_json) VALUES(1,'{}')")
    writer.commit()
    assert eligible(cache, database, [1]) == {1}
    writer.execute("DELETE FROM audio_files WHERE rowid=1")
    writer.execute("INSERT INTO audio_files(rowid,file_name) VALUES(1,'replacement.wav')")
    writer.commit()
    assert eligible(cache, database, [1]) == {1}
    writer.execute("UPDATE audio_details SET rowid=1,metadata_json='{\"is_primary\":false}' WHERE rowid=2")
    writer.commit()
    assert eligible(cache, database, [1, 2]) == {2}

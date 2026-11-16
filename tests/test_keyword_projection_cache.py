import importlib
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


@pytest.mark.parametrize("value", [-1, True, 1.5, "100"])
def test_cache_capacity_rejects_invalid_types(tmp_path, value):
    module = importlib.import_module("sfx_model_kit.keyword_projection_cache")
    with pytest.raises(ValueError):
        module.KeywordProjectionCache(tmp_path / "catalog.sqlite3", max_rows=value)
    with pytest.raises(ValueError):
        module.KeywordProjectionCache(tmp_path / "catalog.sqlite3", max_bytes=value)


@pytest.fixture
def catalog(tmp_path):
    module = importlib.import_module("sfx_model_kit.keyword_projection_cache")
    database = tmp_path / "catalog.sqlite3"
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=OFF;
        PRAGMA foreign_keys=ON;
        CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,applied_at TEXT NOT NULL);
        CREATE TABLE audio_files(id INTEGER PRIMARY KEY,file_name TEXT NOT NULL);
        CREATE TABLE audio_details(file_id INTEGER PRIMARY KEY REFERENCES audio_files(id) ON DELETE CASCADE,
            description TEXT,keywords TEXT,ucs_category TEXT,ucs_subcategory TEXT,metadata_json TEXT);
    """)
    script = Path(module.__file__).with_name("desktop_schema.sql").read_text(encoding="utf-8")
    fragment = script.split("VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));", 1)[1]
    assert "catalog_keyword_revisions" in fragment
    connection.executemany("INSERT INTO schema_migrations VALUES(?,'fixture')", [(version,) for version in range(1, 7)])
    connection.commit()
    connection.executescript(fragment)
    connection.executemany("INSERT INTO audio_files VALUES(?,?)", [(file_id, f"tone-{file_id}.wav") for file_id in range(1, 9)])
    connection.executemany("INSERT INTO audio_details VALUES(?,?,?,?,?,?)", [(file_id, "metal door", "hit", None, None, "{}") for file_id in range(1, 9)])
    connection.commit()
    try:
        yield module, database, connection
    finally:
        connection.close()


@contextmanager
def pinned(database):
    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    connection.execute("BEGIN")
    connection.execute("SELECT rootpage FROM sqlite_schema LIMIT 1").fetchall()
    try:
        yield connection
    finally:
        connection.close()


def tokens(connection, file_ids):
    return {row[0]: row[1] for row in connection.execute(
        "SELECT a.id,r.revision FROM audio_files a LEFT JOIN catalog_keyword_revisions r ON r.file_id=a.id WHERE a.id IN ("
        + ",".join("?" for _ in file_ids) + ")", file_ids)}


def project(cache, database, file_ids):
    with pinned(database) as connection, cache.scope(connection, file_ids) as scope:
        return cache.project(connection, scope, tokens(connection, file_ids))


def test_cache_reuses_exact_projection_and_only_rebuilds_changed_file(catalog):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    initial = project(cache, database, [1, 2, 3])
    assert "tone-1.wav" in initial[1] and "metal door" in initial[1]
    assert project(cache, database, [1, 2, 3]) == initial
    assert cache.statistics["projectedRows"] == 3
    assert cache.statistics["hits"] == 3
    writer.execute("UPDATE audio_details SET description='wood door' WHERE file_id=2")
    writer.commit()
    updated = project(cache, database, [1, 2, 3])
    assert updated[1] == initial[1] and updated[3] == initial[3]
    assert "wood door" in updated[2]
    assert cache.statistics["projectedRows"] == 4


def test_pinned_old_and_new_readers_never_mix_text_and_revision(catalog):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    with pinned(database) as old, cache.scope(old, [1]) as old_scope:
        old_tokens = tokens(old, [1])
        writer.execute("UPDATE audio_details SET description='wood door' WHERE file_id=1")
        writer.commit()
        new = project(cache, database, [1])
        previous = cache.project(old, old_scope, old_tokens)
        assert "metal door" in previous[1] and "wood door" in new[1]
    assert project(cache, database, [1]) == new


def test_rollback_does_not_reuse_uncommitted_projection(catalog):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    initial = project(cache, database, [1])
    writer.execute("BEGIN")
    writer.execute("UPDATE audio_details SET description='temporary' WHERE file_id=1")
    with cache.scope(writer, [1]) as scope:
        assert "temporary" in cache.project(writer, scope, tokens(writer, [1]))[1]
    writer.rollback()
    assert project(cache, database, [1]) == initial


@pytest.mark.parametrize("maximum_rows,maximum_bytes", [(0, 1024), (8, 0), (2, 1024 * 1024), (8, 700)])
def test_capacity_keeps_complete_results_and_a_stable_subset(catalog, maximum_rows, maximum_bytes):
    module, database, _ = catalog
    cache = module.KeywordProjectionCache(database, max_rows=maximum_rows, max_bytes=maximum_bytes)
    initial = project(cache, database, list(range(1, 9)))
    retained = cache.retained_rows
    projected = cache.statistics["projectedRows"]
    assert project(cache, database, list(range(1, 9))) == initial
    assert len(initial) == 8
    assert cache.retained_rows <= maximum_rows and cache.retained_bytes <= maximum_bytes
    assert cache.statistics["projectedRows"] - projected == 8 - retained


def test_oversized_unicode_projection_is_exact_but_not_retained(catalog):
    module, database, writer = catalog
    description = "木门🙂" * 10000
    writer.execute("UPDATE audio_details SET description=? WHERE file_id=1", (description,))
    writer.commit()
    cache = module.KeywordProjectionCache(database, max_bytes=2048)
    assert description in project(cache, database, [1])[1]
    assert cache.retained_rows == 0 and cache.retained_bytes == 0
    assert cache.statistics["peakProjectedBuildBytes"] > 2048


@pytest.mark.parametrize("mutation", [
    "DELETE FROM catalog_keyword_revisions WHERE file_id=1",
    "PRAGMA ignore_check_constraints=ON; UPDATE catalog_keyword_revisions SET revision=x'01' WHERE file_id=1",
])
def test_missing_or_invalid_token_falls_back_without_losing_file(catalog, mutation):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    initial = project(cache, database, [1])
    writer.executescript(mutation)
    assert project(cache, database, [1]) == initial
    assert cache.statistics["projectedRows"] == 2


def test_schema_cookie_or_missing_trigger_disables_stale_hits(catalog):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    project(cache, database, [1])
    trigger = writer.execute("SELECT sql FROM sqlite_schema WHERE name='catalog_keyword_details_update'").fetchone()[0]
    writer.execute("DROP TRIGGER catalog_keyword_details_update")
    writer.execute("UPDATE audio_details SET description='wood door' WHERE file_id=1")
    writer.commit()
    assert "wood door" in project(cache, database, [1])[1]
    writer.execute(trigger)
    writer.commit()
    assert "wood door" in project(cache, database, [1])[1]


def test_clear_or_cancellation_during_build_cannot_repopulate_cache(catalog, monkeypatch):
    module, database, _ = catalog
    cache = module.KeywordProjectionCache(database)
    original = module.keyword_text

    def clear_during_projection(*args):
        cache.clear()
        return original(*args)

    monkeypatch.setattr(module, "keyword_text", clear_during_projection)
    assert "metal door" in project(cache, database, [1])[1]
    assert cache.retained_rows == 0
    context = RequestContext()

    def cancel_during_projection(*args):
        context.cancel()
        return original(*args)

    monkeypatch.setattr(module, "keyword_text", cancel_during_projection)
    with request_context(context), pytest.raises(RequestCancelled):
        project(cache, database, [1])
    assert cache.retained_rows == 0


def test_invalid_json_does_not_admit_a_partial_batch(catalog):
    module, database, writer = catalog
    writer.execute("UPDATE audio_details SET metadata_json='invalid' WHERE file_id=2")
    writer.commit()
    cache = module.KeywordProjectionCache(database)
    with pytest.raises(json.JSONDecodeError):
        project(cache, database, [1, 2])
    assert cache.retained_rows == 0


def test_scope_requires_same_pinned_catalog_and_expires(catalog, tmp_path):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    with pytest.raises(ValueError):
        with cache.scope(writer, [1]):
            pass
    with pinned(database) as connection:
        with cache.scope(connection, [1]) as scope:
            selected = tokens(connection, [1])
        with pytest.raises(ValueError):
            cache.project(connection, scope, selected)
    other = sqlite3.connect(tmp_path / "other.sqlite3")
    other.execute("BEGIN")
    try:
        with pytest.raises(ValueError):
            with cache.scope(other, [1]):
                pass
    finally:
        other.close()


@pytest.mark.parametrize("mutation", [
    "DELETE FROM schema_migrations WHERE version=7",
    "UPDATE schema_migrations SET applied_at='' WHERE version=7",
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "ALTER TABLE audio_details RENAME COLUMN keywords TO old_keywords; ALTER TABLE audio_details ADD COLUMN keywords INTEGER",
])
def test_untrusted_schema_keeps_exact_uncached_results(catalog, mutation):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    initial = project(cache, database, [1])
    writer.executescript(mutation)
    with pinned(database) as connection, cache.scope(connection, [1]) as scope:
        assert not scope.trusted
        actual = cache.project(connection, scope, {1: None})
    assert "metal door" in actual[1] and "tone-1.wav" in actual[1]
    assert cache.retained_rows == 0
    assert initial[1].startswith("tone-1.wav")


@pytest.mark.parametrize("table", ["audio_files", "audio_details", "schema_migrations", "catalog_keyword_revisions"])
def test_temp_shadow_disables_cache_without_using_shadow_projection(catalog, table):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    initial = project(cache, database, [1])
    writer.execute(f"CREATE TEMP TABLE {table}(fake TEXT)")
    writer.execute("BEGIN")
    try:
        with cache.scope(writer, [1]) as scope:
            assert not scope.trusted
            assert cache.project(writer, scope, {1: None}) == initial
        assert cache.retained_rows == 0
    finally:
        writer.rollback()


def test_disjoint_parent_resets_once_instead_of_continuous_eviction(catalog):
    module, database, _ = catalog
    cache = module.KeywordProjectionCache(database, max_rows=2)
    project(cache, database, [1, 2, 3, 4])
    initial = project(cache, database, [5, 6, 7, 8])
    before = cache.statistics
    assert before["workingSetResets"] == 1
    assert project(cache, database, [5, 6, 7, 8]) == initial
    assert cache.statistics["workingSetResets"] == 1
    assert cache.statistics["hits"] - before["hits"] == 2


def test_interleaved_new_publisher_is_not_overwritten_by_old_builder(catalog, monkeypatch):
    module, database, writer = catalog
    cache = module.KeywordProjectionCache(database)
    original = module.keyword_text
    published = []

    def concurrent_publish(*args):
        monkeypatch.setattr(module, "keyword_text", original)
        writer.execute("UPDATE audio_details SET description='newer wood' WHERE file_id=1")
        writer.commit()
        published.append(project(cache, database, [1]))
        return original(*args)

    monkeypatch.setattr(module, "keyword_text", concurrent_publish)
    assert "metal door" in project(cache, database, [1])[1]
    before = cache.statistics["projectedRows"]
    assert project(cache, database, [1]) == published[0]
    assert cache.statistics["projectedRows"] == before


@pytest.mark.parametrize("budget", [800, 2048, 8192, 65536])
def test_retained_charge_survives_dictionary_growth_and_replacement(catalog, budget):
    module, database, writer = catalog
    writer.executemany("INSERT INTO audio_files VALUES(?,?)", [(file_id, f"tone-{file_id}") for file_id in range(9, 420)])
    writer.commit()
    cache = module.KeywordProjectionCache(database, max_bytes=budget)
    for start in range(1, 420, 7):
        selected = list(range(start, min(start + 7, 420)))
        assert len(project(cache, database, selected)) == len(selected)
        assert cache.retained_bytes <= budget
    writer.execute("UPDATE audio_files SET file_name=file_name || '🙂 longer' WHERE id>=400")
    writer.commit()
    assert len(project(cache, database, list(range(400, 420)))) == 20
    assert cache.retained_bytes <= budget


def test_integer_dictionary_index_width_transition_never_exceeds_retained_budget(catalog):
    module, database, writer = catalog
    writer.execute("DELETE FROM audio_details")
    writer.execute("UPDATE audio_files SET file_name='x'")
    writer.executemany("INSERT INTO audio_files VALUES(?,'x')", [(file_id,) for file_id in range(9, 22001)])
    writer.commit()
    charge = sum(sys.getsizeof(value) for value in (1, bytes(16), "x", 0, module._Entry(bytes(16), "x", 0)))
    budget = 21846 * charge + 2 * sys.getsizeof(dict.fromkeys(range(21845))) + 256
    cache = module.KeywordProjectionCache(database, max_rows=22000, max_bytes=budget)
    file_ids = list(range(1, 22001))
    for iteration in range(2):
        before = cache.statistics
        result = {}
        with pinned(database) as connection, cache.scope(connection, file_ids) as scope:
            for start in range(0, len(file_ids), 500):
                result.update(cache.project(connection, scope, tokens(connection, file_ids[start:start + 500])))
                assert cache.retained_bytes <= budget
        assert result == dict.fromkeys(file_ids, "x")
        if iteration:
            assert cache.statistics["hits"] - before["hits"] == cache.retained_rows


@pytest.mark.parametrize("moment", ["before-proof-lock", "during-build", "before-scope"])
def test_retire_permanently_prevents_late_scope_admission(catalog, monkeypatch, moment):
    module, database, _ = catalog
    cache = module.KeywordProjectionCache(database)
    if moment == "before-proof-lock":
        original = module.trusted_schema

        def retire_after_proof(connection):
            proof = original(connection)
            cache.close()
            return proof

        monkeypatch.setattr(module, "trusted_schema", retire_after_proof)
    elif moment == "during-build":
        original = module.keyword_text

        def retire_during_build(*args):
            cache.close()
            return original(*args)

        monkeypatch.setattr(module, "keyword_text", retire_during_build)
    else:
        cache.close()
    assert "metal door" in project(cache, database, [1])[1]
    assert cache.retained_rows == 0 and cache.retained_bytes == 0
    cache.clear()
    assert "metal door" in project(cache, database, [1])[1]
    assert cache.retained_rows == 0

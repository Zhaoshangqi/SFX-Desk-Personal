import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from sfx_model_kit.desktop_store import connect, import_soundseeker
from sfx_model_kit.retrieval_projection import RETRIEVAL_FIELDS
from sfx_model_kit.search_tree import catalog_read
from sfx_model_kit.request_context import RequestCancelled
from sfx_model_kit.semantic_text_index import SemanticTextIndex
from test_desktop_store import fixture_store


@pytest.fixture
def indexed(fixture_store):
    database, source = fixture_store
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        rows = connection.execute("SELECT a.id,a.file_name,d.source_id FROM audio_files a JOIN audio_details d ON d.file_id=a.id ORDER BY a.id").fetchall()
        for file_id, name, source_id in rows:
            metadata = dict.fromkeys(RETRIEVAL_FIELDS, "")
            metadata.update(id=source_id, file_name=name, sm_keywords="armor" if name == "metal.wav" else "",
                            sm_description="armor handling" if name != "bad.wav" else "unrelated",
                            index_status="ready", ingest_state=1)
            connection.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(metadata), file_id))
    return database, rows


def test_matches_independent_native_schema_weights_and_persists(indexed):
    database, rows = indexed
    path = database.parent / "semantic-text-v1.sqlite3"
    cache = SemanticTextIndex(database, path)
    with catalog_read(database) as connection:
        actual = cache.search(connection, '"armor"')
        with sqlite3.connect(":memory:") as reference:
            reference.execute("CREATE VIRTUAL TABLE audio_files_fts USING fts5(file_id UNINDEXED," + ",".join(RETRIEVAL_FIELDS) + ", tokenize='unicode61 remove_diacritics 2')")
            for file_id, raw in connection.execute("SELECT file_id,metadata_json FROM audio_details ORDER BY file_id"):
                metadata = json.loads(raw)
                reference.execute("INSERT INTO audio_files_fts VALUES(" + ",".join("?" for _ in range(12)) + ")", (file_id, *(metadata[field] for field in RETRIEVAL_FIELDS)))
            expected = reference.execute("SELECT file_id,bm25(audio_files_fts,5,3,2.5,2.5,2.5,2,0,0,2,1,1,1) AS score FROM audio_files_fts WHERE audio_files_fts MATCH ? ORDER BY score LIMIT 2000", ('"armor"',)).fetchall()
        assert actual == expected
        assert cache.statistics["projectedRows"] == 3
        assert cache.search(connection, '"armor"') == actual
        assert cache.statistics["projectedRows"] == 3
    cache.close()
    reopened = SemanticTextIndex(database, path)
    try:
        with catalog_read(database) as connection:
            assert reopened.search(connection, '"armor"') == actual
            assert reopened.statistics["projectedRows"] == 0
    finally:
        reopened.close()


def test_fast_query_uses_rank_and_rowid_without_changing_fixture_scores(indexed):
    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / 'fast-text.sqlite3')
    try:
        with catalog_read(database) as connection:
            expected = cache.search(connection, '"armor"')
            statements = []
            cache._connection.set_trace_callback(statements.append)
            assert cache.search(connection, '"armor"', fast=True) == expected
            assert any('SELECT rowid,rank' in statement and 'ORDER BY rank LIMIT' in statement for statement in statements)
    finally:
        cache.close()


def test_complete_query_uses_index_rowid_without_loading_stored_content(indexed):
    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / 'exact-text.sqlite3')
    try:
        with catalog_read(database) as connection:
            expected = cache.search(connection, '"armor"')
            statements = []
            cache._connection.set_trace_callback(statements.append)
            assert cache.search(connection, '"armor"') == expected
            assert any('SELECT rowid,bm25(' in statement for statement in statements)
    finally:
        cache.close()


def test_rowid_projection_preserves_bm25_cutoff_ties():
    with sqlite3.connect(':memory:') as connection:
        connection.execute('CREATE VIRTUAL TABLE documents USING fts5(file_id UNINDEXED, description)')
        connection.executemany('INSERT INTO documents(rowid,file_id,description) VALUES(?,?,?)',
            [(identifier, identifier, 'metal armor' if identifier % 3 else 'armor') for identifier in reversed(range(1, 4001))])
        for expression in ('armor', 'metal', 'metal OR armor'):
            suffix = ' FROM documents WHERE documents MATCH ? ORDER BY score LIMIT 2000'
            expected = connection.execute('SELECT file_id,bm25(documents,5,3) AS score' + suffix, (expression,)).fetchall()
            actual = connection.execute('SELECT rowid,bm25(documents,5,3) AS score' + suffix, (expression,)).fetchall()
            assert actual == expected


def test_unchanged_queries_do_not_rewrite_restart_proof(indexed, monkeypatch):
    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / "semantic-text-v1.sqlite3", persist_validation=True)
    publications = []
    original = cache._restart.put

    def observe(binding, payload):
        publications.append(binding)
        return original(binding, payload)

    monkeypatch.setattr(cache._restart, "put", observe)
    try:
        with catalog_read(database) as connection:
            expected = cache.search(connection, '"armor"')
            assert cache.search(connection, '"armor"') == expected
            count = len(publications)
            assert count > 0
            assert cache.search(connection, '"armor"') == expected
            assert len(publications) == count
        with connect(database) as connection:
            connection.execute("UPDATE audio_details SET metadata_json=replace(metadata_json,'armor','shield')")
        with catalog_read(database) as connection:
            assert cache.search(connection, '"armor"') == []
            assert cache.search(connection, '"shield"')
            assert len(publications) > count
            count = len(publications)
            assert cache.search(connection, '"shield"')
            assert len(publications) == count
    finally:
        cache.close()


def test_updates_deletes_and_metadata_only_eligibility(indexed):
    database, rows = indexed
    cache = SemanticTextIndex(database, database.parent / "semantic-text-v1.sqlite3")
    try:
        with catalog_read(database) as connection:
            cache.search(connection, '"armor"')
        with connect(database) as connection:
            metadata = json.loads(connection.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (rows[0][0],)).fetchone()[0])
            metadata.update(index_status="invalid")
            connection.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(metadata), rows[0][0]))
            connection.execute("DELETE FROM audio_files WHERE id=?", (rows[1][0],))
        with catalog_read(database) as connection:
            assert cache.search(connection, '"armor"') == []
            assert cache.statistics["projectedRows"] == 4
    finally:
        cache.close()


def test_rejects_wrong_catalog_and_unpinned_read(indexed, tmp_path):
    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / "semantic-text-v1.sqlite3")
    try:
        with sqlite3.connect(database) as connection:
            with pytest.raises(ValueError, match="事务"):
                cache.search(connection, '"armor"')
        with sqlite3.connect(tmp_path / "wrong.sqlite3") as connection:
            connection.execute("BEGIN")
            with pytest.raises(ValueError, match="目录"):
                cache.search(connection, '"armor"')
    finally:
        cache.close()


def test_cancelled_sync_rolls_back_and_can_retry(indexed, monkeypatch):
    import sfx_model_kit.semantic_text_index as module

    database, _ = indexed
    cache = SemanticTextIndex(database, database.parent / "semantic-text-v1.sqlite3")
    original = module.project_record
    projected = []

    def cancel_second(record):
        projected.append(record["id"])
        if len(projected) == 2:
            raise RequestCancelled()
        return original(record)

    try:
        with catalog_read(database) as connection:
            monkeypatch.setattr(module, "project_record", cancel_second)
            with pytest.raises(RequestCancelled):
                cache.search(connection, '"armor"')
            assert cache._connection.execute("SELECT count(*) FROM records").fetchone()[0] == 0
            monkeypatch.setattr(module, "project_record", original)
            assert len(cache.search(connection, '"armor"')) == 2
    finally:
        cache.close()


def test_missing_revision_fails_closed_instead_of_dropping_material(indexed):
    database, rows = indexed
    with connect(database) as connection:
        connection.execute("DELETE FROM catalog_keyword_revisions WHERE file_id=?", (rows[0][0],))
    cache = SemanticTextIndex(database, database.parent / "semantic-text-v1.sqlite3")
    try:
        with catalog_read(database) as connection:
            with pytest.raises(ValueError, match="修订"):
                cache.search(connection, '"armor"')
    finally:
        cache.close()


def test_binding_rejection_cannot_be_bypassed_by_retry(indexed):
    database, _ = indexed
    path = database.parent / "semantic-text-v1.sqlite3"
    cache = SemanticTextIndex(database, path)
    try:
        with catalog_read(database) as connection:
            cache.search(connection, '"armor"')
            with sqlite3.connect(path) as damaged:
                damaged.execute("UPDATE binding SET database_path='wrong'")
            for _ in range(2):
                with pytest.raises(ValueError, match="身份"):
                    cache.search(connection, '"armor"')
    finally:
        cache.close()


def test_external_cache_row_loss_is_repaired_from_owned_catalog(indexed):
    database, _ = indexed
    path = database.parent / "semantic-text-v1.sqlite3"
    cache = SemanticTextIndex(database, path)
    try:
        with catalog_read(database) as connection:
            expected = cache.search(connection, '"armor"')
            with sqlite3.connect(path) as damaged:
                table = damaged.execute("SELECT table_name FROM libraries").fetchone()[0]
                damaged.execute("DELETE FROM " + table + " WHERE rowid=?", (expected[0][0],))
            assert cache.search(connection, '"armor"') == expected
    finally:
        cache.close()


@pytest.mark.parametrize("fast_path", [True, False])
def test_shared_cache_writer_cannot_change_pinned_search(indexed, monkeypatch, fast_path):
    import sfx_model_kit.semantic_text_index as module

    database, rows = indexed
    file_id = rows[0][0]
    if not fast_path:
        monkeypatch.setattr(module, "trusted_search_revision", lambda connection: None)
    with connect(database) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
    path = database.parent / "shared.sqlite3"
    older = SemanticTextIndex(database, path)
    newer = SemanticTextIndex(database, path)
    start = Event()
    attempted = Event()
    committed = Event()

    def update_cache():
        assert start.wait(5)
        with catalog_read(database) as fresh:
            attempted.set()
            result = newer.search(fresh, '"freshword"')
            committed.set()
            return result

    try:
        with catalog_read(database) as old:
            assert older.search(old, '"freshword"') == []
            with catalog_read(database) as matching:
                assert newer.search(matching, '"freshword"') == []
            with connect(database) as writer:
                raw = json.loads(writer.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (file_id,)).fetchone()[0])
                raw["sm_keywords"] = "freshword"
                writer.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(raw), file_id))
            original = older._verify_cache

            def interleave(cache):
                original(cache)
                start.set()
                assert attempted.wait(5)
                committed.wait(0.2)

            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(update_cache)
                monkeypatch.setattr(older, "_verify_cache", interleave)
                assert older.search(old, '"freshword"') == []
                assert [hit[0] for hit in future.result(timeout=5)] == [file_id]
            monkeypatch.setattr(older, "_verify_cache", original)
            assert older.search(old, '"freshword"') == []
    finally:
        start.set()
        older.close()
        newer.close()


@pytest.mark.parametrize("fast_path", [True, False])
def test_external_text_changes_are_repaired_even_without_row_loss(indexed, monkeypatch, fast_path):
    import sfx_model_kit.semantic_text_index as module

    database, rows = indexed
    if not fast_path:
        monkeypatch.setattr(module, "trusted_search_revision", lambda connection: None)
    path = database.parent / "content.sqlite3"
    cache = SemanticTextIndex(database, path)
    try:
        with catalog_read(database) as reader:
            expected = cache.search(reader, '"armor"')
            assert cache.search(reader, '"alienword"') == []
            with sqlite3.connect(path) as external:
                table = external.execute("SELECT table_name FROM libraries LIMIT 1").fetchone()[0]
                external.execute("UPDATE " + table + " SET sm_keywords='alienword' WHERE rowid=?", (rows[0][0],))
            assert cache.search(reader, '"alienword"') == []
            assert cache.search(reader, '"armor"') == expected
    finally:
        cache.close()


def test_cancelled_external_cache_repair_remains_untrusted_until_retry(indexed, monkeypatch):
    import sfx_model_kit.semantic_text_index as module

    database, rows = indexed
    path = database.parent / "repair.sqlite3"
    cache = SemanticTextIndex(database, path)
    try:
        with catalog_read(database) as reader:
            expected = cache.search(reader, '"armor"')
            with sqlite3.connect(path) as external:
                table = external.execute("SELECT table_name FROM libraries LIMIT 1").fetchone()[0]
                external.execute("UPDATE " + table + " SET sm_keywords='alienword' WHERE rowid=?", (rows[0][0],))
            original = module.project_record

            def cancel(record):
                raise RequestCancelled()

            monkeypatch.setattr(module, "project_record", cancel)
            with pytest.raises(RequestCancelled):
                cache.search(reader, '"alienword"')
            assert not cache._connection.in_transaction
            monkeypatch.setattr(module, "project_record", original)
            assert cache.search(reader, '"alienword"') == []
            assert cache.search(reader, '"armor"') == expected
    finally:
        cache.close()

from test_semantic_text_index import indexed
from test_desktop_store import fixture_store
from sfx_model_kit.semantic_text_index import SemanticTextIndex
from sfx_model_kit.search_tree import catalog_read
import sqlite3


def test_valid_restart_proof_is_not_republished(indexed, monkeypatch):
    database, _ = indexed
    path = database.parent / 'semantic-text-v1.sqlite3'
    first = SemanticTextIndex(database, path, persist_validation=True)
    second = SemanticTextIndex(database, path, persist_validation=True)
    try:
        with catalog_read(database) as connection:
            expected = first.search(connection, '"armor"')
            first.search(connection, '"armor"')
            publications = []
            monkeypatch.setattr(second._restart, 'put', lambda *args: publications.append(args))
            assert second.search(connection, '"armor"') == expected
            assert not publications
    finally:
        second.close()
        first.close()


def test_unchanged_sealed_index_skips_full_verification_on_reopen(indexed):
    database, _ = indexed
    path = database.parent / 'semantic-text-v1.sqlite3'
    for iteration in range(3):
        index = SemanticTextIndex(database, path, persist_validation=True)
        statements = []
        try:
            index._open().set_trace_callback(statements.append)
            with catalog_read(database) as connection:
                assert index.search(connection, '"armor"')
            if iteration == 2:
                assert not any('SELECT count(*) FROM records' in sql for sql in statements)
        finally:
            index.close()
    with sqlite3.connect(path) as writer:
        table = writer.execute('SELECT table_name FROM libraries LIMIT 1').fetchone()[0]
        writer.execute('DELETE FROM ' + table)
    reopened = SemanticTextIndex(database, path, persist_validation=True)
    try:
        with catalog_read(database) as connection:
            assert reopened.search(connection, '"armor"')
        assert reopened.statistics['projectedRows'] == 3
    finally:
        reopened.close()

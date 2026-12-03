import importlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from sfx_model_kit import desktop_store


ROOT = Path(__file__).parents[1]
INITIAL = (ROOT / "src/sfx_model_kit/desktop_initial_schema.sql").read_text()
SHARED = (ROOT / "src/sfx_model_kit/desktop_schema.sql").read_text()
TABLE = "catalog_search_revisions"
TRIGGERS = {f"catalog_search_{source}_{action}" for source in ("file", "details", "keyword")
            for action in ("insert", "delete", "update")}


def trust(connection):
    spec = importlib.util.find_spec("sfx_model_kit.catalog_search_revision")
    assert spec is not None, "schema8 trusted search revision helper is required"
    return importlib.import_module(spec.name).trusted_search_revision(connection)


def seed(connection):
    connection.executescript("""
        INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('owned','Owned','E:/synthetic','kept','kept');
        INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('other','Other','E:/other','kept','kept');
        INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
        VALUES(1,'owned','E:/synthetic/1.wav','1.wav','1','wav','E:/synthetic',10,1,'kept'),
              (2,'owned','E:/synthetic/2.wav','2.wav','2','wav','E:/synthetic',10,1,'kept');
        INSERT INTO audio_details(file_id,source_id,description) VALUES(1,'source1','kept');
    """)


def legacy(path, version):
    marker = f"VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(INITIAL + SHARED[:SHARED.index(marker) + len(marker)])
        seed(connection)
        connection.execute("UPDATE schema_migrations SET applied_at='kept'")
        connection.commit()


@pytest.fixture
def catalog():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(INITIAL + SHARED)
        seed(connection)
        connection.execute("BEGIN")
        yield connection


def test_schema8_head_and_single_constrained_revision(catalog):
    assert catalog.execute("SELECT max(version) FROM schema_migrations").fetchone() == (8,)
    assert {row[0] for row in catalog.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'catalog_search_%' AND type='trigger'")} == TRIGGERS
    token, schema_version = trust(catalog)
    assert type(token) is bytes and len(token) == 16 and type(schema_version) is int
    assert catalog.execute(f"SELECT id,revision FROM {TABLE}").fetchall() == [(1, token)]
    for value in (None, "x" * 16, b"", bytes(15), bytes(17)):
        with pytest.raises(sqlite3.IntegrityError):
            catalog.execute(f"UPDATE {TABLE} SET revision=?", (value,))


def test_requires_a_pinned_transaction(catalog):
    catalog.rollback()
    assert trust(catalog) is None
    catalog.execute("BEGIN")
    assert trust(catalog) is not None


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_windows_sql_line_endings_do_not_invalidate_the_catalog(newline):
    from sfx_model_kit.keyword_projection_cache import trusted_schema

    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript((INITIAL + SHARED).replace("\n", newline))
        seed(connection)
        connection.execute("BEGIN")
        assert trusted_schema(connection) is not None
        assert trust(connection) is not None
        connection.executescript("DROP TRIGGER catalog_keyword_details_update")
        connection.execute("BEGIN")
        assert trusted_schema(connection) is None
        assert trust(connection) is None


@pytest.mark.parametrize("sql", [
    "UPDATE audio_files SET available=0 WHERE id=1",
    "UPDATE audio_files SET library_id='other' WHERE id=1",
    "UPDATE audio_files SET rowid=3 WHERE id=1",
    "UPDATE audio_files SET file_name='changed' WHERE id=1",
    "UPDATE audio_files SET path='E:/changed.wav' WHERE id=1",
    "DELETE FROM audio_files WHERE id=1",
    "INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES('owned','E:/3','3','3','wav','E:/',1,1,'kept')",
    "UPDATE audio_details SET source_id='changed' WHERE file_id=1",
    "UPDATE audio_details SET rowid=2 WHERE file_id=1",
    "UPDATE audio_details SET metadata_json='{} changed' WHERE file_id=1",
    "UPDATE audio_details SET description='changed' WHERE file_id=1",
    "INSERT INTO audio_details(file_id,source_id) VALUES(2,'new')",
    "DELETE FROM audio_details WHERE file_id=1",
    "UPDATE catalog_keyword_revisions SET revision=randomblob(16) WHERE file_id=1",
    "DELETE FROM catalog_keyword_revisions WHERE file_id=1",
    "INSERT OR REPLACE INTO catalog_keyword_revisions(file_id) VALUES(1)",
])
@pytest.mark.parametrize("recursive", [0, 1])
def test_all_catalog_mutations_rotate_root_even_without_foreign_keys(catalog, sql, recursive):
    catalog.execute(f"PRAGMA recursive_triggers={recursive}")
    assert catalog.execute("PRAGMA foreign_keys").fetchone() == (0,)
    before = trust(catalog)
    catalog.execute(sql)
    after = trust(catalog)
    assert after is not None and before[0] != after[0] and before[1] == after[1]


def test_damaged_keyword_revision_rotates_root_without_row_scan(catalog):
    before = trust(catalog)
    catalog.execute("PRAGMA ignore_check_constraints=ON")
    catalog.execute("UPDATE catalog_keyword_revisions SET revision='damaged' WHERE file_id=1")
    assert trust(catalog)[0] != before[0]


def test_history_favorites_tags_and_noop_searches_do_not_rotate_root(catalog):
    before = trust(catalog)
    catalog.execute("INSERT INTO search_history VALUES('query','semantic','now')")
    catalog.execute("INSERT INTO user_search_history VALUES('signature','{}','now')")
    catalog.execute("INSERT INTO favorites VALUES(1,'annotation')")
    catalog.execute("INSERT INTO file_tags VALUES(1,'tag')")
    assert trust(catalog) == before


def test_root_and_nested_savepoint_roll_back_atomically(catalog):
    before = trust(catalog)
    catalog.execute("SAVEPOINT outer_change")
    catalog.execute("UPDATE audio_details SET source_id='changed'")
    first = trust(catalog)
    catalog.execute("SAVEPOINT inner_change")
    catalog.execute("DELETE FROM catalog_keyword_revisions WHERE file_id=1")
    second = trust(catalog)
    assert len({before[0], first[0], second[0]}) == 3
    catalog.execute("ROLLBACK TO inner_change")
    assert trust(catalog) == first
    catalog.execute("ROLLBACK TO outer_change")
    assert trust(catalog) == before


@pytest.mark.parametrize("damage", [
    "DROP TRIGGER catalog_search_details_update",
    "DROP TRIGGER catalog_keyword_details_update",
    "DROP TRIGGER catalog_search_keyword_delete; CREATE TRIGGER catalog_search_keyword_delete AFTER DELETE ON catalog_keyword_revisions BEGIN SELECT 1; END",
    "CREATE TRIGGER forged AFTER UPDATE ON audio_details BEGIN SELECT 1; END",
    "CREATE TEMP TRIGGER forged AFTER UPDATE ON main.audio_files BEGIN SELECT 1; END",
    "CREATE TEMP TABLE AUDIO_FILES(id)",
    "CREATE TEMP VIEW catalog_search_revisions AS SELECT 1 AS id,randomblob(16) AS revision",
    "CREATE TEMP TABLE schema_migrations(version,applied_at)",
    "DELETE FROM catalog_search_revisions",
    "PRAGMA ignore_check_constraints=ON; UPDATE catalog_search_revisions SET revision='wrong'",
    "PRAGMA ignore_check_constraints=ON; INSERT INTO catalog_search_revisions(id) VALUES(2)",
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "DELETE FROM schema_migrations WHERE version=7",
    "UPDATE schema_migrations SET applied_at='' WHERE version=8",
    "PRAGMA writable_schema=ON; UPDATE sqlite_schema SET sql=replace(sql,'source_id TEXT','source_id BLOB') WHERE name='audio_details'; PRAGMA writable_schema=OFF; PRAGMA schema_version=999",
])
def test_missing_malformed_shadowed_or_future_schema_is_untrusted(catalog, damage):
    assert trust(catalog) is not None
    catalog.executescript(damage)
    catalog.execute("BEGIN")
    assert trust(catalog) is None


def test_schema7_has_no_fastpath_and_upgrade_does_not_scan_catalog(tmp_path, monkeypatch):
    path = tmp_path / "owned.sqlite3"
    legacy(path, 7)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("BEGIN")
        assert trust(connection) is None
        before = connection.execute("SELECT * FROM catalog_keyword_revisions ORDER BY file_id").fetchall()
    original = sqlite3.connect

    def guarded(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_authorizer(lambda action, table, *_: sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ
                                  and table in ("audio_files", "audio_details", "catalog_keyword_revisions") else sqlite3.SQLITE_OK)
        return connection

    monkeypatch.setattr(sqlite3, "connect", guarded)
    desktop_store.initialize(path)
    desktop_store.initialize(path)
    with closing(original(path)) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (8,)
        assert connection.execute("SELECT * FROM catalog_keyword_revisions ORDER BY file_id").fetchall() == before
        assert connection.execute("SELECT count(*) FROM schema_migrations WHERE applied_at='kept'").fetchone() == (7,)


def test_trust_reads_no_catalog_rows_or_data_version(catalog):
    statements = []
    trust(catalog)
    catalog.set_trace_callback(statements.append)
    catalog.set_authorizer(lambda action, table, *_: sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ
                           and table in ("audio_files", "audio_details", "catalog_keyword_revisions") else sqlite3.SQLITE_OK)
    assert trust(catalog) is not None
    assert not any("data_version" in statement.lower() for statement in statements)


def test_commits_from_other_connections_and_wal_snapshots(tmp_path):
    path = tmp_path / "owned.sqlite3"
    legacy(path, 7)
    desktop_store.initialize(path)
    with closing(sqlite3.connect(path)) as writer, closing(sqlite3.connect(path)) as reader:
        writer.execute("PRAGMA journal_mode=WAL")
        reader.execute("BEGIN")
        first = trust(reader)
        writer.execute("INSERT INTO search_history VALUES('query','semantic','now')")
        writer.commit()
        reader.rollback()
        reader.execute("BEGIN")
        assert trust(reader) == first
        writer.execute("UPDATE audio_details SET source_id='changed'")
        writer.commit()
        assert trust(reader) == first
        reader.rollback()
        reader.execute("BEGIN")
        assert trust(reader)[0] != first[0]


@pytest.mark.parametrize("damage", [
    "DROP TABLE catalog_search_revisions",
    "DELETE FROM catalog_search_revisions",
    "DROP TRIGGER catalog_search_file_update",
    "DROP TRIGGER catalog_keyword_details_update",
    "DROP TRIGGER catalog_search_keyword_delete; CREATE TRIGGER catalog_search_keyword_delete AFTER DELETE ON catalog_keyword_revisions BEGIN SELECT 1; END",
    "PRAGMA ignore_check_constraints=ON; UPDATE catalog_search_revisions SET revision='bad'",
    "PRAGMA ignore_check_constraints=ON; INSERT INTO catalog_search_revisions(id) VALUES(2)",
])
def test_startup_rejects_damaged_schema8_without_repair(tmp_path, damage):
    path = tmp_path / "owned.sqlite3"
    legacy(path, 8)
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(damage)
    before = path.read_bytes()
    with pytest.raises((ValueError, sqlite3.Error)):
        desktop_store.initialize(path)
    assert path.read_bytes() == before


def test_failed_schema8_migration_rolls_back_ddl_and_history(tmp_path):
    path = tmp_path / "owned.sqlite3"
    legacy(path, 7)
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript("CREATE TRIGGER reject_eight BEFORE INSERT ON schema_migrations "
                                 "WHEN new.version=8 BEGIN SELECT RAISE(ABORT,'owned eight failure'); END;")
    before = path.read_bytes()
    with pytest.raises(sqlite3.IntegrityError, match="owned eight failure"):
        desktop_store.initialize(path)
    assert path.read_bytes() == before
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT count(*) FROM sqlite_schema WHERE name LIKE 'catalog_search_%'").fetchone() == (0,)
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (7,)
        connection.execute("DROP TRIGGER reject_eight")
    desktop_store.initialize(path)


def test_row_factory_does_not_change_trust(catalog):
    before = trust(catalog)
    catalog.row_factory = sqlite3.Row
    assert trust(catalog) == before

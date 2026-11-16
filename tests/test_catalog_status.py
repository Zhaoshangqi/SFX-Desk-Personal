import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

import pytest


PROJECT_ROOT = Path(__file__).parents[1]
INITIAL_SCHEMA = (PROJECT_ROOT / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text()
DESKTOP_SCHEMA = (PROJECT_ROOT / "src/sfx_model_kit/desktop_schema.sql").read_text()


@contextmanager
def catalog_database(version=6, populated=False):
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(INITIAL_SCHEMA)
    if version > 1:
        marker = f"VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
        schema = DESKTOP_SCHEMA.split(marker)[0] + marker
        connection.executescript(schema)
    if populated:
        populate_catalog(connection, vectors=version > 1)
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def add_library(connection, library_id="library"):
    connection.execute(
        "INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES(?,?,?,?,?)",
        (library_id, library_id, f"/synthetic/{library_id}", "now", "now"),
    )


def add_file(connection, file_id, library_id="library", available=1):
    connection.execute(
        "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,"
        "size_bytes,modified_ns,available,created_at) VALUES(?,?,?,?,?,'wav',?,100,1,?,'now')",
        (file_id, library_id, f"/synthetic/{file_id}.wav", f"{file_id}.wav", str(file_id),
         "/synthetic", available),
    )


def add_generation(connection, generation_id, state="active", library_id="library"):
    connection.execute(
        "INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,"
        "row_count,created_at,activated_at) VALUES(?,?,'synthetic',512,?,99,'now','now')",
        (generation_id, library_id, state),
    )


def populate_catalog(connection, vectors=True):
    add_library(connection)
    add_file(connection, 1)
    add_file(connection, 2, available=0)
    add_file(connection, 3)
    add_generation(connection, "active")
    add_generation(connection, "overlap")
    add_generation(connection, "staging", state="building")
    if vectors:
        connection.executemany(
            "INSERT INTO vector_rows(generation_id,row_index,file_id) VALUES(?,?,?)",
            [("active", 0, 1), ("active", 1, 2), ("overlap", 0, 2), ("staging", 0, 3)],
        )


def revisions(connection):
    return tuple(connection.execute(
        "SELECT files_revision,vectors_revision FROM catalog_count_revisions WHERE id=1"
    ).fetchone())


def count_statements(statements):
    return [statement for statement in statements
            if statement.lstrip().upper().startswith("SELECT") and "COUNT(" in statement.upper()]


@contextmanager
def snapshot(connection):
    connection.execute("BEGIN")
    try:
        yield connection
    finally:
        connection.rollback()


@pytest.fixture
def database():
    with catalog_database(populated=True) as connection:
        yield connection


@pytest.fixture
def cache():
    assert find_spec("sfx_model_kit.catalog_status") is not None, "CatalogStatusCache is not implemented"
    from sfx_model_kit.catalog_status import CatalogStatusCache

    return CatalogStatusCache()


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("populated", [False, True])
def test_current_migration_upgrades_empty_and_existing_catalogs(version, populated, cache):
    with catalog_database(version, populated) as connection:
        before = connection.execute("SELECT * FROM audio_files").fetchall()
        connection.executescript(DESKTOP_SCHEMA)
        versions = connection.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        assert versions == [(1,), (2,), (3,), (4,), (5,), (6,), (7,), (8,)]
        assert connection.execute("SELECT * FROM audio_files").fetchall() == before
        assert len(revisions(connection)) == 2
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        with snapshot(connection):
            assert cache.counts(connection) == {
                "files": 3 if populated else 0,
                "vectors": 2 if populated and version > 1 else 0,
            }


def test_migration_five_is_idempotent_and_revision_state_is_bounded(database):
    assert database.execute("SELECT version FROM schema_migrations WHERE version=5").fetchone() == (5,)
    before = revisions(database)
    database.executescript(DESKTOP_SCHEMA)
    database.executescript(DESKTOP_SCHEMA)
    assert revisions(database) == before
    assert database.execute("SELECT id FROM catalog_count_revisions").fetchall() == [(1,)]
    before_insert = revisions(database)
    add_file(database, 4)
    assert revisions(database)[0] != before_insert[0]
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("INSERT INTO catalog_count_revisions(id) VALUES(2)")


@pytest.mark.parametrize("populated", [False, True])
@pytest.mark.parametrize("row_factory", [None, sqlite3.Row])
def test_counts_preserve_health_semantics(cache, populated, row_factory):
    with catalog_database(populated=populated) as connection:
        connection.row_factory = row_factory
        with snapshot(connection):
            assert cache.counts(connection) == {"files": 3 if populated else 0, "vectors": 2 if populated else 0}
            assert connection.in_transaction


def test_warm_snapshots_skip_counts_and_clear_forces_refresh(database, cache):
    statements = []
    database.set_trace_callback(statements.append)
    with snapshot(database):
        result = cache.counts(database)
    assert len(count_statements(statements)) == 2
    result["files"] = -1
    result["vectors"] = -1
    statements.clear()
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    assert not count_statements(statements)
    assert not any("DATA_VERSION" in statement.upper() for statement in statements)
    cache.clear()
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    assert len(count_statements(statements)) == 2


@pytest.mark.parametrize("statements", [
    ("INSERT INTO favorites(file_id) VALUES(1)", "UPDATE favorites SET note='note'", "DELETE FROM favorites"),
    ("INSERT INTO file_tags VALUES(1,'metal')", "UPDATE file_tags SET tag='door'", "DELETE FROM file_tags"),
    ("INSERT INTO interaction_history(file_id,action,used_at) VALUES(1,'play','now')",),
    ("INSERT INTO search_history VALUES('door','keyword','now')",),
    ("INSERT INTO user_search_history VALUES('signature','{}','now')",),
    ("INSERT INTO audio_details(file_id,description) VALUES(1,'metal door')",),
    ("UPDATE audio_files SET available=1-available",),
    ("UPDATE audio_files SET file_name='renamed.wav' WHERE id=1",),
    ("UPDATE vector_rows SET row_index=row_index+10",),
    ("UPDATE vector_rows SET file_id=file_id,generation_id=generation_id",),
    ("UPDATE vector_generations SET matrix_path='synthetic.bin',row_count=123,activated_at='later'",),
    ("UPDATE vector_generations SET state=state,id=id",),
    ("UPDATE vector_generations SET state='retired' WHERE id='staging'",),
    ("UPDATE vector_rows SET file_id=1 WHERE generation_id='staging'",),
    ("DELETE FROM vector_rows WHERE generation_id='staging'",),
    ("INSERT INTO vector_rows VALUES('staging',1,1)",),
    ("DELETE FROM vector_generations WHERE id='staging'",),
])
def test_irrelevant_writes_retain_revisions_and_warm_counts(database, cache, statements):
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    before = revisions(database)
    with database:
        for statement in statements:
            database.execute(statement)
    assert revisions(database) == before
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    assert not count_statements(traced)


@pytest.mark.parametrize("statement,expected,recount", [
    ("DELETE FROM audio_files WHERE id=3", {"files": 2, "vectors": 2}, (True, False)),
    ("DELETE FROM audio_files WHERE id=1", {"files": 2, "vectors": 1}, (True, True)),
    ("UPDATE audio_files SET size_bytes=200 WHERE id=1", {"files": 3, "vectors": 1}, (False, True)),
    ("UPDATE audio_files SET modified_ns=2 WHERE id=1", {"files": 3, "vectors": 1}, (False, True)),
    ("INSERT INTO vector_rows VALUES('active',2,3)", {"files": 3, "vectors": 3}, (False, True)),
    ("DELETE FROM vector_rows WHERE generation_id='active' AND file_id=1", {"files": 3, "vectors": 1}, (False, True)),
    ("DELETE FROM vector_rows WHERE generation_id='overlap'", {"files": 3, "vectors": 2}, (False, True)),
    ("UPDATE vector_rows SET file_id=3 WHERE generation_id='active' AND file_id=1", {"files": 3, "vectors": 2}, (False, True)),
    ("UPDATE vector_rows SET generation_id='staging',row_index=1 WHERE generation_id='active' AND file_id=1", {"files": 3, "vectors": 1}, (False, True)),
    ("UPDATE vector_rows SET generation_id='active',row_index=2 WHERE generation_id='staging'", {"files": 3, "vectors": 3}, (False, True)),
    ("UPDATE vector_generations SET state='retired' WHERE id='active'", {"files": 3, "vectors": 1}, (False, True)),
    ("UPDATE vector_generations SET state='active' WHERE id='staging'", {"files": 3, "vectors": 3}, (False, True)),
    ("DELETE FROM vector_generations WHERE id='active'", {"files": 3, "vectors": 1}, (False, True)),
    ("DELETE FROM libraries", {"files": 0, "vectors": 0}, (True, True)),
    ("INSERT OR REPLACE INTO vector_generations(id,library_id,embedding_space_id,dimension,state,created_at) "
     "VALUES('active','library','synthetic',512,'retired','now')", {"files": 3, "vectors": 1}, (False, True)),
])
def test_relevant_mutations_refresh_only_affected_counts(database, cache, statement, expected, recount):
    with snapshot(database):
        cache.counts(database)
    before = revisions(database)
    with database:
        database.execute(statement)
    after = revisions(database)
    assert tuple(previous != current for previous, current in zip(before, after)) == recount
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert cache.counts(database) == expected
    counted = count_statements(traced)
    assert len(counted) == sum(recount)
    assert any("FROM audio_files" in statement for statement in counted) == recount[0]
    assert any("FROM vector_rows" in statement for statement in counted) == recount[1]
    assert database.execute("PRAGMA foreign_key_check").fetchall() == []


def test_file_insertion_refreshes_files_without_counting_vectors(database, cache):
    with snapshot(database):
        cache.counts(database)
    before = revisions(database)
    with database:
        add_file(database, 4, available=0)
    after = revisions(database)
    assert before[0] != after[0]
    assert before[1] == after[1]
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert cache.counts(database) == {"files": 4, "vectors": 2}
    assert len(count_statements(traced)) == 1


def test_generation_insert_and_atomic_activation_are_visible(database, cache):
    with snapshot(database):
        cache.counts(database)
    with database:
        add_generation(database, "replacement", state="building")
        database.execute("INSERT INTO vector_rows VALUES('replacement',0,3)")
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    with database:
        database.execute("UPDATE vector_generations SET state='retired' WHERE state='active'")
        database.execute("UPDATE vector_generations SET state='active' WHERE id='replacement'")
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 1}


def test_library_cascade_handles_cross_library_vector_membership(database, cache):
    with database:
        add_library(database, "other")
        add_file(database, 4, library_id="other")
        add_generation(database, "other", library_id="other")
        database.executemany("INSERT INTO vector_rows VALUES(?,?,?)", [
            ("active", 2, 4), ("other", 0, 1), ("other", 1, 4),
        ])
    with snapshot(database):
        assert cache.counts(database) == {"files": 4, "vectors": 3}
    with database:
        database.execute("DELETE FROM libraries WHERE id='library'")
    with snapshot(database):
        assert cache.counts(database) == {"files": 1, "vectors": 1}
        assert database.execute("SELECT * FROM vector_rows").fetchall() == [("other", 1, 4)]
        assert database.execute("PRAGMA foreign_key_check").fetchall() == []


def test_rollback_without_observation_retains_warm_cache(database, cache):
    with snapshot(database):
        cache.counts(database)
    before = revisions(database)
    with snapshot(database):
        database.execute("DELETE FROM libraries")
        assert revisions(database) != before
    assert revisions(database) == before
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
    assert not count_statements(traced)


@pytest.mark.parametrize("first,second,dirty,expected", [
    ("INSERT INTO audio_files VALUES(4,'library','/synthetic/4.wav','4.wav','4','wav','/synthetic',100,1,1,'now')",
     "DELETE FROM audio_files WHERE id=3", {"files": 4, "vectors": 2}, {"files": 2, "vectors": 2}),
    ("INSERT INTO vector_rows VALUES('active',2,3)",
     "DELETE FROM vector_rows WHERE generation_id='active' AND file_id=1",
     {"files": 3, "vectors": 3}, {"files": 3, "vectors": 1}),
])
def test_rolled_back_cache_entry_cannot_match_a_different_transaction(database, cache, first, second, dirty, expected):
    before = revisions(database)
    with snapshot(database):
        database.execute(first)
        assert cache.counts(database) == dirty
        rolled_back = revisions(database)
    assert revisions(database) == before
    with database:
        database.execute(second)
    assert revisions(database) != rolled_back
    with snapshot(database):
        assert cache.counts(database) == expected


def test_savepoint_rollback_restores_revision_and_counts(database, cache):
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}
        before = revisions(database)
        database.execute("SAVEPOINT mutation")
        database.execute("DELETE FROM libraries")
        assert cache.counts(database) == {"files": 0, "vectors": 0}
        database.execute("ROLLBACK TO mutation")
        database.execute("RELEASE mutation")
        assert revisions(database) == before
        assert cache.counts(database) == {"files": 3, "vectors": 2}
        assert database.in_transaction


def test_failed_count_does_not_publish_a_partial_cache_entry(database, cache):
    with snapshot(database):
        cache.counts(database)
    with database:
        database.execute("DELETE FROM audio_files WHERE id=1")

    def deny_vector_reads(action, table_name, column_name, schema_name, trigger_name):
        return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table_name == "vector_rows" else sqlite3.SQLITE_OK

    database.set_authorizer(deny_vector_reads)
    with snapshot(database):
        with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
            cache.counts(database)
    database.set_authorizer(None)
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert cache.counts(database) == {"files": 2, "vectors": 1}
    assert len(count_statements(traced)) == 2


def test_cache_instances_and_different_catalogs_do_not_share_counts(database, cache):
    from sfx_model_kit.catalog_status import CatalogStatusCache

    with snapshot(database):
        cache.counts(database)
    traced = []
    database.set_trace_callback(traced.append)
    with snapshot(database):
        assert CatalogStatusCache().counts(database) == {"files": 3, "vectors": 2}
    assert len(count_statements(traced)) == 2
    with catalog_database() as empty:
        with snapshot(empty):
            assert cache.counts(empty) == {"files": 0, "vectors": 0}
    with snapshot(database):
        assert cache.counts(database) == {"files": 3, "vectors": 2}


def test_fresh_connections_and_concurrent_readers_share_one_bounded_entry(database, cache):
    address = f"file:catalog-status-{uuid4().hex}?mode=memory&cache=shared"
    anchor = sqlite3.connect(address, uri=True)
    database.backup(anchor)

    def read_counts():
        connection = sqlite3.connect(address, uri=True)
        traced = []
        connection.set_trace_callback(traced.append)
        try:
            with snapshot(connection):
                result = cache.counts(connection)
            return result, count_statements(traced)
        finally:
            connection.close()

    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda unused: read_counts(), range(12)))
        assert all(result == {"files": 3, "vectors": 2} for result, statements in results)
        assert sum(len(statements) for result, statements in results) == 2
        with anchor:
            anchor.execute("UPDATE vector_generations SET state='retired' WHERE id='active'")
        result, statements = read_counts()
        assert result == {"files": 3, "vectors": 1}
        assert len(statements) == 1
    finally:
        anchor.close()

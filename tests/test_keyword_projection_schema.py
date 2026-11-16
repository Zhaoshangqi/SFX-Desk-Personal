import sqlite3
import runpy
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from sfx_model_kit import desktop_store


ROOT = Path(__file__).parents[1]
INITIAL = (ROOT / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text()
SHARED = (ROOT / "src/sfx_model_kit/desktop_schema.sql").read_text()
TABLE = "catalog_keyword_revisions"
TRIGGERS = {
    "catalog_keyword_file_insert", "catalog_keyword_file_delete", "catalog_keyword_file_update",
    "catalog_keyword_details_insert", "catalog_keyword_details_delete", "catalog_keyword_details_update",
}


def legacy(database, version=6):
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("BEGIN;" + INITIAL)
        if version > 1:
            marker = f"VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
            connection.executescript("BEGIN;" + SHARED[:SHARED.index(marker) + len(marker)])
        connection.execute("UPDATE schema_migrations SET applied_at='kept'")
        connection.commit()


def seed(connection):
    connection.execute(
        "INSERT INTO libraries(id,name,root_path,created_at,updated_at) "
        "VALUES('owned','Owned','E:/owned-synthetic','kept','kept')"
    )
    for file_id in (1, 2, 3):
        connection.execute(
            "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,"
            "size_bytes,modified_ns,created_at) VALUES(?,'owned',?,?,?,'wav','E:/owned-synthetic',10,1,'kept')",
            (file_id, f"E:/owned-synthetic/{file_id}.wav", f"{file_id}.wav", str(file_id)),
        )


def tokens(connection):
    return dict(connection.execute(f"SELECT file_id,revision FROM {TABLE}"))


def snapshot(connection):
    objects = connection.execute("SELECT type,name,sql FROM sqlite_schema ORDER BY name").fetchall()
    tables = [name for kind, name, _ in objects if kind == "table"]
    return objects, {name: connection.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
                     for name in tables if not name.endswith(("_idx", "_config"))}


@pytest.fixture
def catalog():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript("PRAGMA foreign_keys=ON;" + INITIAL + SHARED)
        seed(connection)
        connection.commit()
        yield connection


@pytest.mark.parametrize("version", range(1, 8))
def test_populated_upgrade_preserves_old_rows_tokens_and_history(tmp_path, version):
    database = tmp_path / "owned.sqlite3"
    legacy(database, version)
    with closing(sqlite3.connect(database)) as connection:
        seed(connection)
        if version >= 2:
            connection.execute("INSERT INTO audio_details(file_id,description) VALUES(1,'kept text')")
        connection.commit()
        before = snapshot(connection)
    desktop_store.initialize(database)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (8,)
        for name, rows in before[1].items():
            current = connection.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
            assert current[:version] == rows if name == "schema_migrations" else current == rows
        revisions = tokens(connection)
        assert set(revisions) == {1, 2, 3}
        assert len(set(revisions.values())) == 3
        assert all(type(value) is bytes and len(value) == 16 for value in revisions.values())
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_fresh_shared_schema_has_exact_contract(tmp_path):
    database = tmp_path / "owned.sqlite3"
    legacy(database, 1)
    desktop_store.initialize(database)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (8,)
        assert {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type='trigger' AND name LIKE 'catalog_keyword_%'"
        )} == TRIGGERS
        foreign_key = connection.execute(f"PRAGMA foreign_key_list({TABLE})").fetchone()
        assert foreign_key[2:7] == ("audio_files", "file_id", "id", "CASCADE", "CASCADE")
        for sql, in connection.execute(
            "SELECT sql FROM sqlite_schema WHERE name IN ('catalog_keyword_file_update','catalog_keyword_details_update')"
        ):
            assert "UPDATE OF" not in sql.upper()
            assert " IS NOT " in sql.upper()


def test_null_safe_projection_predicates_on_nullable_synthetic_inputs():
    marker = "VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
    block = SHARED.split(marker, 1)[1].split("INSERT OR IGNORE INTO schema_migrations", 1)[0]
    assert "CREATE TABLE IF NOT EXISTS catalog_keyword_revisions" in block
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript("CREATE TABLE audio_files(id INTEGER PRIMARY KEY,file_name TEXT);"
            "CREATE TABLE audio_details(file_id INTEGER PRIMARY KEY,metadata_json TEXT,description TEXT,"
            "keywords TEXT,ucs_category TEXT,ucs_subcategory TEXT);")
        connection.executescript(block)
        connection.execute("INSERT INTO audio_files VALUES(1,NULL)")
        connection.execute("INSERT INTO audio_details(file_id) VALUES(1)")
        for table, column in [("audio_files", "file_name"), *[("audio_details", column) for column in
                ("metadata_json", "description", "keywords", "ucs_category", "ucs_subcategory")]]:
            before = tokens(connection)
            connection.execute(f"UPDATE {table} SET {column}=NULL")
            assert tokens(connection) == before
            for value in ("", None):
                before = tokens(connection)
                connection.execute(f"UPDATE {table} SET {column}=?", (value,))
                assert tokens(connection)[1] != before[1]


def test_head_reopen_is_read_only_and_does_not_repair_missing_revision(tmp_path, monkeypatch):
    database = tmp_path / "owned.sqlite3"
    legacy(database)
    desktop_store.initialize(database)
    with closing(sqlite3.connect(database)) as connection:
        seed(connection)
        connection.execute(f"DELETE FROM {TABLE} WHERE file_id=2")
        connection.commit()
        before = snapshot(connection)
    original_connect = sqlite3.connect
    statements = []

    def observed_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        connection.set_authorizer(lambda action, table, *_:
            sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table in
            ("audio_files", "audio_details", TABLE) else sqlite3.SQLITE_OK)
        return connection

    monkeypatch.setattr(sqlite3, "connect", observed_connect)
    desktop_store.initialize(database)
    assert not any(sql.lstrip().upper().startswith(("CREATE ", "INSERT ", "UPDATE ", "DELETE "))
                   for sql in statements)
    with closing(original_connect(database)) as connection:
        assert snapshot(connection) == before


@pytest.mark.parametrize("recursive", [0, 1])
def test_missing_details_updates_and_delete_are_per_file(catalog, recursive):
    catalog.execute(f"PRAGMA recursive_triggers={recursive}")
    before = tokens(catalog)
    catalog.execute("INSERT INTO audio_details(file_id,description) VALUES(1,'text')")
    inserted = tokens(catalog)
    assert inserted[1] != before[1]
    assert inserted[2] == before[2]
    for column in ("metadata_json", "description", "keywords", "ucs_category", "ucs_subcategory"):
        before = tokens(catalog)
        catalog.execute(f"UPDATE audio_details SET {column}=? WHERE file_id=1", ("changed " + column,))
        assert tokens(catalog)[1] != before[1]
        assert tokens(catalog)[2] == before[2]
    before = tokens(catalog)
    catalog.execute("DELETE FROM audio_details WHERE file_id=1")
    assert tokens(catalog)[1] != before[1]
    assert set(tokens(catalog)) == {1, 2, 3}


def test_noop_unrelated_and_filename_updates_preserve_other_revisions(catalog):
    catalog.execute("INSERT INTO audio_details(file_id) VALUES(1)")
    before = tokens(catalog)
    identity = catalog.execute("SELECT * FROM catalog_identity_revisions").fetchall()
    counts = catalog.execute("SELECT * FROM catalog_count_revisions").fetchall()
    catalog.execute("UPDATE audio_files SET file_name=file_name,id=id,available=0,stem='ignored',path=path,size_bytes=size_bytes")
    catalog.execute("UPDATE audio_details SET file_id=file_id,description=description,metadata_json=metadata_json,"
                    "duration_ms=10,channels=2,sample_rate=48000,source_id='ignored',vendor='ignored',"
                    "collection='ignored',ucs_catid='ignored',ucs_confidence=0.5")
    catalog.execute("INSERT INTO favorites VALUES(1,'note')")
    assert tokens(catalog) == before
    catalog.execute("UPDATE audio_files SET file_name='new.wav' WHERE id=1")
    assert tokens(catalog)[1] != before[1]
    assert tokens(catalog)[2] == before[2]
    assert catalog.execute("SELECT * FROM catalog_identity_revisions").fetchall() == identity
    assert catalog.execute("SELECT * FROM catalog_count_revisions").fetchall() == counts


@pytest.mark.parametrize("alias", ["id", "rowid", "_rowid_", "oid"])
@pytest.mark.parametrize("recursive", [0, 1])
def test_file_alias_reassignment_and_update_replace(catalog, alias, recursive):
    catalog.execute(f"PRAGMA recursive_triggers={recursive}")
    before = tokens(catalog)
    catalog.execute(f"UPDATE audio_files SET {alias}=4 WHERE id=1")
    assert set(tokens(catalog)) == {2, 3, 4}
    assert tokens(catalog)[4] not in before.values()
    catalog.execute(f"UPDATE OR REPLACE audio_files SET {alias}=2 WHERE id=4")
    assert set(tokens(catalog)) == {2, 3}
    assert tokens(catalog)[2] not in before.values()
    assert catalog.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("alias", ["file_id", "rowid", "_rowid_", "oid"])
@pytest.mark.parametrize("recursive", [0, 1])
def test_details_alias_movement_and_update_replace_rotate_both_files(catalog, alias, recursive):
    catalog.execute(f"PRAGMA recursive_triggers={recursive}")
    catalog.execute("INSERT INTO audio_details(file_id,description) VALUES(1,'first'),(2,'second')")
    before = tokens(catalog)
    catalog.execute(f"UPDATE audio_details SET {alias}=3 WHERE file_id=1")
    moved = tokens(catalog)
    assert moved[1] != before[1] and moved[3] != before[3] and moved[2] == before[2]
    catalog.execute(f"UPDATE OR REPLACE audio_details SET {alias}=2 WHERE file_id=3")
    replaced = tokens(catalog)
    assert replaced[2] != moved[2] and replaced[3] != moved[3] and replaced[1] == moved[1]


@pytest.mark.parametrize("recursive", [0, 1])
def test_insert_replace_and_library_cascade_do_not_resurrect_tokens(catalog, recursive):
    catalog.execute(f"PRAGMA recursive_triggers={recursive}")
    catalog.execute("INSERT INTO audio_details(file_id) VALUES(1)")
    before = tokens(catalog)
    catalog.execute("INSERT OR REPLACE INTO audio_details(file_id) VALUES(1)")
    assert tokens(catalog)[1] != before[1]
    before = tokens(catalog)
    catalog.execute("INSERT OR REPLACE INTO audio_files SELECT * FROM audio_files WHERE id=1")
    assert tokens(catalog)[1] != before[1]
    assert catalog.execute("SELECT * FROM audio_details").fetchall() == []
    catalog.execute("INSERT OR REPLACE INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,"
                    "modified_ns,created_at) SELECT 4,library_id,path,file_name,stem,extension,parent_path,size_bytes,"
                    "modified_ns,created_at FROM audio_files WHERE id=2")
    assert set(tokens(catalog)) == {1, 3, 4}
    catalog.execute("DELETE FROM libraries WHERE id='owned'")
    assert tokens(catalog) == {}


def test_transaction_and_savepoint_rollback_restore_tokens(catalog):
    before = tokens(catalog)
    catalog.execute("BEGIN")
    catalog.execute("UPDATE audio_files SET file_name='changed' WHERE id=1")
    changed = tokens(catalog)
    catalog.execute("SAVEPOINT nested")
    catalog.execute("INSERT INTO audio_details(file_id,description) VALUES(2,'nested')")
    assert tokens(catalog)[2] != changed[2]
    catalog.execute("ROLLBACK TO nested")
    assert tokens(catalog) == changed
    catalog.rollback()
    assert tokens(catalog) == before
    catalog.execute("UPDATE audio_files SET file_name='different' WHERE id=1")
    assert tokens(catalog)[1] not in (before[1], changed[1])


@pytest.mark.parametrize("value", [None, "x" * 16, b"", bytes(15), bytes(17)])
def test_token_constraint_rejects_invalid_shapes(catalog, value):
    with pytest.raises(sqlite3.IntegrityError):
        catalog.execute(f"UPDATE {TABLE} SET revision=? WHERE file_id=1", (value,))


@pytest.mark.parametrize("damage", [
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "DELETE FROM schema_migrations WHERE version=3",
    "UPDATE schema_migrations SET applied_at='' WHERE version=6",
    "DROP TRIGGER catalog_identity_update",
    "UPDATE catalog_identity_revisions SET revision=x'01'",
    "DELETE FROM catalog_count_revisions",
    "DROP TABLE saved_searches",
    "DROP TABLE schema_migrations; CREATE TABLE schema_migrations(version TEXT,applied_at TEXT);"
    "INSERT INTO schema_migrations VALUES('6','kept')",
])
def test_invalid_legacy_rejected_before_writes(tmp_path, damage):
    database = tmp_path / "owned.sqlite3"
    legacy(database)
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(damage)
    before = database.read_bytes()
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        desktop_store.initialize(database)
    assert database.read_bytes() == before


@pytest.mark.parametrize("failure", ["backfill", "version", "coverage"])
def test_v7_upgrade_failure_is_atomic(tmp_path, monkeypatch, failure):
    database = tmp_path / "owned.sqlite3"
    legacy(database)
    with closing(sqlite3.connect(database)) as connection:
        seed(connection)
        connection.commit()
        before = snapshot(connection)
    original_connect = sqlite3.connect

    def failing_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        if failure == "coverage":
            connection.create_function("randomblob", 1, lambda _: bytes(1))
        else:
            target = TABLE if failure == "backfill" else "schema_migrations"
            connection.set_authorizer(lambda action, table, *_:
                sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_INSERT and table == target else sqlite3.SQLITE_OK)
        return connection

    monkeypatch.setattr(sqlite3, "connect", failing_connect)
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        desktop_store.initialize(database)
    with closing(original_connect(database)) as connection:
        assert snapshot(connection) == before


@pytest.mark.parametrize("damage", [
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "DELETE FROM schema_migrations WHERE version=3",
])
def test_rejected_wal_is_not_checkpointed(tmp_path, damage):
    source = tmp_path / "owned-source.sqlite3"
    target = tmp_path / "owned-target.sqlite3"
    legacy(source)
    with closing(sqlite3.connect(source)) as anchor:
        anchor.executescript("PRAGMA journal_mode=WAL; PRAGMA wal_checkpoint(TRUNCATE); PRAGMA wal_autocheckpoint=0;")
        anchor.executescript(damage)
        target.write_bytes(source.read_bytes())
        target_wal = Path(str(target) + "-wal")
        target_wal.write_bytes(Path(str(source) + "-wal").read_bytes())
        before = target.read_bytes(), target_wal.read_bytes()
        with pytest.raises((ValueError, sqlite3.DatabaseError)):
            desktop_store.initialize(target)
        assert (target.read_bytes(), target_wal.read_bytes()) == before


KP02_DAMAGE = [
    *[(f"missing-{event}", f"DROP TRIGGER audio_files_after_{event}")
      for event in ("insert", "delete", "update")],
    *[(f"forged-{event}", f"DROP TRIGGER audio_files_after_{event}; "
       f"CREATE TRIGGER audio_files_after_{event} AFTER {event.upper()} ON audio_files BEGIN SELECT 1; END;")
      for event in ("insert", "delete", "update")],
    ("file-null-constraint", "PRAGMA writable_schema=ON; UPDATE sqlite_schema "
     "SET sql=replace(sql,'file_name TEXT NOT NULL','file_name TEXT') WHERE name='audio_files'; "
     "PRAGMA writable_schema=OFF; PRAGMA schema_version=777"),
    ("library-null-constraint", "PRAGMA writable_schema=ON; UPDATE sqlite_schema "
     "SET sql=replace(sql,'root_path TEXT NOT NULL UNIQUE','root_path TEXT UNIQUE') WHERE name='libraries'; "
     "PRAGMA writable_schema=OFF; PRAGMA schema_version=777"),
    *[(f"{damage}-{prefix}-{suffix}", f"DROP TABLE {prefix}_{suffix}; " +
       (f"CREATE TABLE {prefix}_{suffix}(broken TEXT)" if damage == "forged" else ""))
      for prefix, suffixes in (("audio_files_fts", ("data", "idx", "docsize", "config")),
                               ("detail_fts", ("data", "idx", "docsize", "config", "content")))
      for suffix in suffixes for damage in ("missing", "forged")],
]


@pytest.mark.parametrize("version", [6, 7, 8])
@pytest.mark.parametrize("journal", ["delete", "wal"])
@pytest.mark.parametrize("label,damage", KP02_DAMAGE, ids=[label for label, _ in KP02_DAMAGE])
def test_kp02_v1_damage_is_rejected_in_readonly_preflight(tmp_path, monkeypatch, version, journal, label, damage):
    source = tmp_path / "owned-source.sqlite3"
    target = tmp_path / "owned-target.sqlite3"
    legacy(source, version)
    original_connect = sqlite3.connect
    with closing(original_connect(source)) as anchor:
        seed(anchor)
        anchor.commit()
        if journal == "wal":
            anchor.executescript("PRAGMA journal_mode=WAL; PRAGMA wal_checkpoint(TRUNCATE); PRAGMA wal_autocheckpoint=0;")
        anchor.executescript(damage)
        history = anchor.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
        target.write_bytes(source.read_bytes())
        target_wal = Path(str(target) + "-wal")
        if journal == "wal":
            target_wal.write_bytes(Path(str(source) + "-wal").read_bytes())
        before = target.read_bytes(), target_wal.read_bytes() if target_wal.exists() else None
        opened = []
        statements = []

        def observed_connect(*args, **kwargs):
            opened.append((str(args[0]), kwargs.get("uri", False)))
            connection = original_connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        monkeypatch.setattr(sqlite3, "connect", observed_connect)
        with pytest.raises((ValueError, sqlite3.DatabaseError)):
            desktop_store.initialize(target)
        assert len(opened) == 1 and opened[0][1] and opened[0][0].endswith("?mode=ro"), (label, opened)
        assert not any("BEGIN IMMEDIATE" in statement.upper() for statement in statements)
        assert (target.read_bytes(), target_wal.read_bytes() if target_wal.exists() else None) == before
        with closing(original_connect(target.as_uri() + "?mode=ro", uri=True)) as reader:
            assert reader.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall() == history


def test_kp02_immediate_recheck_rejects_damage_after_preflight(tmp_path, monkeypatch):
    database = tmp_path / "owned.sqlite3"
    legacy(database)
    original_connect = desktop_store.connect
    damaged_bytes = []

    @contextmanager
    def changed_connect(path):
        with closing(sqlite3.connect(path)) as writer:
            writer.execute("DROP TRIGGER audio_files_after_insert")
        damaged_bytes.append(path.read_bytes())
        with original_connect(path) as connection:
            yield connection

    monkeypatch.setattr(desktop_store, "connect", changed_connect)
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        desktop_store.initialize(database)
    assert len(damaged_bytes) == 1 and database.read_bytes() == damaged_bytes[0]
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (6,)
        assert connection.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'catalog_keyword_%'").fetchall() == []


def test_kp02_worker_v1_resource_has_exact_native_parity():
    resource = ROOT / "src/sfx_model_kit/desktop_initial_schema.sql"
    assert resource.is_file(), "Worker-local canonical v1 resource is missing"
    assert resource.read_bytes() == (ROOT / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_bytes()


def test_kp02_worker_collection_includes_canonical_v1_without_building():
    from PyInstaller.utils.hooks import collect_data_files

    assert "--collect-data sfx_model_kit" in (ROOT / "scripts/build-personal.ps1").read_text()
    collected = {(Path(source).name, destination) for source, destination in collect_data_files("sfx_model_kit")}
    assert ("desktop_initial_schema.sql", "sfx_model_kit") in collected
    assert ("desktop_schema.sql", "sfx_model_kit") in collected


def test_kp02_worker_layout_validates_without_rust_repository(tmp_path, monkeypatch):
    resource = ROOT / "src/sfx_model_kit/desktop_initial_schema.sql"
    assert resource.is_file(), "Worker-local canonical v1 resource is missing"
    package = tmp_path / "worker" / "sfx_model_kit"
    package.mkdir(parents=True)
    for name in ("desktop_store.py", "desktop_schema.sql", "desktop_initial_schema.sql"):
        (package / name).write_bytes((ROOT / "src/sfx_model_kit" / name).read_bytes())
    database = tmp_path / "owned.sqlite3"
    legacy(database)
    module = runpy.run_path(str(package / "desktop_store.py"))
    original_read = Path.read_text
    reads = []

    def packaged_read(path, *args, **kwargs):
        assert path.parent == package, f"Initialization depended on a repository resource: {path}"
        reads.append(path.name)
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", packaged_read)
    module["initialize"](database)
    module["initialize"](database)
    assert "desktop_initial_schema.sql" in reads
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone() == (8,)

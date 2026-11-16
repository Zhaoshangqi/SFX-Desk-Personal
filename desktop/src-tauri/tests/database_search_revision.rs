use rusqlite::Connection;
use sfx_desk_personal_core::db::{open_database, open_existing_database};
use std::{path::Path, process::Command};

const INITIAL: &str = include_str!("../src/db/migrations/0001_initial.sql");
const SHARED: &str = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");

fn legacy(path: &Path) -> Connection {
    let connection = Connection::open(path).unwrap();
    let marker = "VALUES(7,strftime('%Y-%m-%dT%H:%M:%fZ','now'));";
    connection.execute_batch(INITIAL).unwrap();
    connection
        .execute_batch(&SHARED[..SHARED.find(marker).unwrap() + marker.len()])
        .unwrap();
    connection.execute_batch("INSERT INTO libraries(id,name,root_path,created_at,updated_at)
        VALUES('owned','Owned','E:/synthetic','kept','kept');
        INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
        VALUES(1,'owned','E:/synthetic/1.wav','1.wav','1','wav','E:/synthetic',10,1,'kept');
        INSERT INTO audio_details(file_id,source_id,metadata_json) VALUES(1,'source1','{\"kept\":true}');
        UPDATE schema_migrations SET applied_at='kept';").unwrap();
    connection
}

fn revision(connection: &Connection) -> Vec<u8> {
    connection
        .query_row(
            "SELECT revision FROM catalog_search_revisions WHERE id=1",
            [],
            |row| row.get(0),
        )
        .unwrap()
}

#[test]
fn seven_upgrades_without_backfill_and_python_trusts_native_schema() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("owned.sqlite3");
    let connection = legacy(&path);
    connection
        .execute("DELETE FROM catalog_keyword_revisions", [])
        .unwrap();
    drop(connection);
    let connection = open_database(&path).unwrap();
    assert_eq!(
        connection
            .query_row("SELECT max(version) FROM schema_migrations", [], |row| row
                .get::<_, i64>(
                0
            ))
            .unwrap(),
        8
    );
    assert_eq!(
        connection
            .query_row(
                "SELECT count(*) FROM catalog_keyword_revisions",
                [],
                |row| row.get::<_, i64>(0)
            )
            .unwrap(),
        0
    );
    assert_eq!(
        connection
            .query_row(
                "SELECT count(*) FROM schema_migrations WHERE applied_at='kept'",
                [],
                |row| row.get::<_, i64>(0)
            )
            .unwrap(),
        7
    );
    assert_eq!(
        connection
            .query_row("SELECT metadata_json FROM audio_details", [], |row| row
                .get::<_, String>(
                0
            ))
            .unwrap(),
        "{\"kept\":true}"
    );
    let token = revision(&connection);
    assert_eq!(token.len(), 16);
    drop(connection);
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let python = root.join(if cfg!(windows) {
        ".venv/Scripts/python.exe"
    } else {
        ".venv/bin/python"
    });
    let output = Command::new(python).args(["-B", "-c",
        "import sqlite3,sys; from sfx_model_kit.catalog_search_revision import trusted_search_revision; connection=sqlite3.connect(sys.argv[1]); connection.execute('BEGIN'); proof=trusted_search_revision(connection); assert proof is not None; print(proof[0].hex()); connection.close()"])
        .arg(&path).env("PYTHONPATH", root.join("src")).current_dir(root).output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert_eq!(
        String::from_utf8_lossy(&output.stdout).trim(),
        hex::encode(&token)
    );
    for reopened in [
        open_database(&path).unwrap(),
        open_existing_database(&path).unwrap(),
    ] {
        assert_eq!(revision(&reopened), token);
        assert_eq!(reopened.total_changes(), 0);
    }
}

#[test]
fn catalog_mutations_rotate_and_rollback_but_history_does_not() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("owned.sqlite3");
    drop(legacy(&path));
    let connection = open_database(&path).unwrap();
    connection
        .execute_batch("PRAGMA foreign_keys=OFF; PRAGMA recursive_triggers=OFF;")
        .unwrap();
    let before = revision(&connection);
    connection
        .execute_batch(
            "INSERT INTO search_history VALUES('query','semantic','now');
        INSERT INTO user_search_history VALUES('signature','{}','now');
        INSERT INTO favorites VALUES(1,'now'); INSERT INTO file_tags VALUES(1,'tag');",
        )
        .unwrap();
    assert_eq!(revision(&connection), before);
    for sql in [
        "UPDATE audio_files SET available=0 WHERE id=1",
        "UPDATE audio_details SET source_id='changed' WHERE file_id=1",
        "DELETE FROM catalog_keyword_revisions WHERE file_id=1",
        "UPDATE catalog_keyword_revisions SET revision=randomblob(16) WHERE file_id=1",
        "PRAGMA ignore_check_constraints=ON; UPDATE catalog_keyword_revisions SET revision='bad' WHERE file_id=1",
        "UPDATE audio_files SET _rowid_=2 WHERE id=1",
        "UPDATE audio_details SET oid=2 WHERE file_id=1",
    ] {
        connection.execute_batch("BEGIN").unwrap();
        connection.execute_batch(sql).unwrap();
        assert_ne!(revision(&connection), before, "{sql}");
        connection.execute_batch("ROLLBACK").unwrap();
        assert_eq!(revision(&connection), before, "{sql}");
    }
}

#[test]
fn damaged_search_schema_is_rejected_without_repair() {
    for damage in [
        "DROP TABLE catalog_search_revisions",
        "DELETE FROM catalog_search_revisions",
        "DROP TRIGGER catalog_search_details_update",
        "DROP TRIGGER catalog_keyword_details_update",
        "DROP TRIGGER catalog_search_keyword_delete; CREATE TRIGGER catalog_search_keyword_delete AFTER DELETE ON catalog_keyword_revisions BEGIN SELECT 1; END",
        "PRAGMA ignore_check_constraints=ON; UPDATE catalog_search_revisions SET revision='bad'",
        "PRAGMA ignore_check_constraints=ON; INSERT INTO catalog_search_revisions(id) VALUES(2)",
    ] {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("owned.sqlite3");
        let connection = open_database(&path).unwrap();
        connection
            .execute_batch("PRAGMA journal_mode=DELETE")
            .unwrap();
        connection.execute_batch(damage).unwrap();
        drop(connection);
        let before = std::fs::read(&path).unwrap();
        for startup in [true, false] {
            let result = if startup {
                open_database(&path)
            } else {
                open_existing_database(&path)
            };
            assert!(result.is_err(), "{damage}: startup={startup}");
            drop(result);
            assert_eq!(std::fs::read(&path).unwrap(), before, "{damage}");
        }
    }
}

#[test]
fn failed_eight_migration_rolls_back_ddl_and_history() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("owned.sqlite3");
    let connection = legacy(&path);
    connection
        .execute_batch(
            "CREATE TRIGGER reject_eight BEFORE INSERT ON schema_migrations
        WHEN new.version=8 BEGIN SELECT RAISE(ABORT,'owned eight failure'); END;",
        )
        .unwrap();
    drop(connection);
    let before = std::fs::read(&path).unwrap();
    let error = open_database(&path).unwrap_err();
    assert!(error.to_string().contains("owned eight failure"), "{error}");
    assert_eq!(std::fs::read(&path).unwrap(), before);
    let connection = Connection::open(&path).unwrap();
    assert_eq!(
        connection
            .query_row(
                "SELECT count(*) FROM sqlite_schema WHERE name LIKE 'catalog_search_%'",
                [],
                |row| row.get::<_, i64>(0)
            )
            .unwrap(),
        0
    );
    connection
        .execute_batch("DROP TRIGGER reject_eight")
        .unwrap();
    drop(connection);
    assert!(open_database(&path).is_ok());
}

use rusqlite::Connection;
use sfx_desk_personal_core::db::{open_database, open_existing_database};
use std::path::Path;

fn legacy_five(path: &Path) -> Connection {
    let connection = Connection::open(path).unwrap();
    connection
        .execute_batch(include_str!("../src/db/migrations/0001_initial.sql"))
        .unwrap();
    let schema = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");
    let marker = "VALUES(5,strftime('%Y-%m-%dT%H:%M:%fZ','now'));";
    let ending = schema.find(marker).unwrap() + marker.len();
    connection.execute_batch(&schema[..ending]).unwrap();
    connection
}

fn token(connection: &Connection) -> Vec<u8> {
    connection
        .query_row(
            "SELECT revision FROM catalog_identity_revisions WHERE id=1",
            [],
            |row| row.get(0),
        )
        .unwrap()
}

fn seed(connection: &Connection) {
    connection.execute_batch(
        "INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('lib','lib','E:/synthetic','now','now');
         INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
         VALUES(1,'lib','E:/synthetic/one.wav','one.wav','one','wav','E:/synthetic',100,1,'now');",
    ).unwrap();
}

#[test]
fn schema_five_requires_startup_then_identity_token_survives_reopen() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("app.sqlite3");
    let connection = legacy_five(&path);
    seed(&connection);
    drop(connection);
    assert!(open_existing_database(&path).is_err());
    let connection = open_database(&path).unwrap();
    let original = token(&connection);
    assert_eq!(original.len(), 16);
    assert_eq!(
        connection
            .query_row("SELECT count(*) FROM audio_files", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        1
    );
    drop(connection);
    let connection = open_database(&path).unwrap();
    assert_eq!(token(&connection), original);
    drop(connection);
    assert_eq!(token(&open_existing_database(&path).unwrap()), original);
}

#[test]
fn native_identity_trigger_covers_aliases_but_not_metadata() {
    for alias in ["id", "rowid", "_rowid_", "oid"] {
        let directory = tempfile::tempdir().unwrap();
        let connection = open_database(&directory.path().join("app.sqlite3")).unwrap();
        seed(&connection);
        let original = token(&connection);
        connection
            .execute(
                "UPDATE audio_files SET available=0,file_name='new.wav',size_bytes=size_bytes",
                [],
            )
            .unwrap();
        assert_eq!(token(&connection), original);
        connection
            .execute(&format!("UPDATE audio_files SET {alias}=2 WHERE id=1"), [])
            .unwrap();
        assert_ne!(token(&connection), original);
    }
}

#[test]
fn native_replace_and_foreign_key_cascade_rotate_identity() {
    let directory = tempfile::tempdir().unwrap();
    let connection = open_database(&directory.path().join("app.sqlite3")).unwrap();
    seed(&connection);
    let original = token(&connection);
    connection.execute_batch("PRAGMA recursive_triggers=OFF;
        INSERT OR REPLACE INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
        SELECT id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at FROM audio_files WHERE id=1;").unwrap();
    let replacement = token(&connection);
    assert_ne!(replacement, original);
    connection
        .execute("DELETE FROM libraries WHERE id='lib'", [])
        .unwrap();
    assert_ne!(token(&connection), replacement);
    assert_eq!(
        connection
            .query_row("SELECT count(*) FROM audio_files", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn malformed_identity_state_is_rejected_without_repair() {
    for mutation in [
        "UPDATE catalog_identity_revisions SET revision=x'01'",
        "DELETE FROM catalog_identity_revisions",
        "DROP TRIGGER catalog_identity_update",
        "PRAGMA ignore_check_constraints=ON; INSERT INTO catalog_identity_revisions(id) VALUES(2)",
    ] {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("app.sqlite3");
        let connection = open_database(&path).unwrap();
        connection.execute_batch(mutation).unwrap();
        drop(connection);
        let before = std::fs::read(&path).unwrap();
        assert!(open_existing_database(&path).is_err());
        assert!(open_database(&path).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), before);
    }
}

#[test]
fn legacy_bad_count_token_blocks_upgrade_before_identity_creation() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("app.sqlite3");
    let connection = legacy_five(&path);
    connection
        .execute(
            "UPDATE catalog_count_revisions SET files_revision=x'01'",
            [],
        )
        .unwrap();
    drop(connection);
    let before = std::fs::read(&path).unwrap();
    assert!(open_database(&path).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), before);
}

#[test]
fn failed_schema_six_upgrade_rolls_back_identity_objects() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("app.sqlite3");
    let connection = legacy_five(&path);
    connection.execute_batch("CREATE TRIGGER reject_six BEFORE INSERT ON schema_migrations WHEN new.version=6 BEGIN SELECT RAISE(ABORT,'identity rollback'); END;").unwrap();
    drop(connection);
    let failure = open_database(&path).unwrap_err();
    assert!(failure.to_string().contains("identity rollback"));
    let connection = Connection::open(&path).unwrap();
    assert_eq!(
        connection
            .query_row("SELECT max(version) FROM schema_migrations", [], |row| row
                .get::<_, i64>(
                0
            ))
            .unwrap(),
        5
    );
    assert_eq!(
        connection
            .query_row(
                "SELECT count(*) FROM sqlite_schema WHERE name LIKE 'catalog_identity_%'",
                [],
                |row| row.get::<_, i64>(0)
            )
            .unwrap(),
        0
    );
}

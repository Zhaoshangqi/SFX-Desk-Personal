use std::{fs, path::Path, time::Duration};

use rusqlite::Connection;
use sfx_desk_personal_core::{
    db::{open_database, open_existing_database},
    library::{list_libraries, search_audio_files},
};

fn seed_library(connection: &Connection) {
    connection
        .execute_batch(
            "INSERT INTO libraries(id,name,root_path,file_count,failed_count,created_at,updated_at)
             VALUES('library','Library','E:/synthetic-library',157738,7,'before','before');
             INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
             VALUES('library','E:/synthetic-library/metal.wav','metal.wav','metal','wav','E:/synthetic-library',4,1,'before');",
        )
        .unwrap();
}

fn assert_rejected_without_mutation(path: &Path) {
    let before = fs::read(path).unwrap();
    let result = open_existing_database(path);
    let rejected = result.is_err();
    drop(result);
    assert!(
        fs::read(path).unwrap() == before,
        "hot open mutated the database"
    );
    assert!(rejected, "hot open accepted an unsupported database");
}

#[test]
fn library_read_finishes_while_unrelated_wal_writer_is_still_active() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("app.sqlite3");
    let writer = open_database(&database_path).unwrap();
    seed_library(&writer);
    writer
        .execute_batch("BEGIN IMMEDIATE; INSERT INTO app_settings VALUES('held','{}','now');")
        .unwrap();
    let (sender, receiver) = std::sync::mpsc::channel();
    let reader = std::thread::spawn(move || {
        let result = open_existing_database(&database_path)
            .map_err(|error| error.to_string())
            .and_then(|connection| list_libraries(&connection).map_err(|error| error.to_string()));
        sender.send(result).unwrap();
    });
    let result = receiver.recv_timeout(Duration::from_secs(2));
    assert!(!writer.is_autocommit());
    writer.execute_batch("ROLLBACK").unwrap();
    reader.join().unwrap();
    let libraries = result
        .expect("reader waited for an unrelated WAL writer")
        .unwrap();
    assert_eq!(libraries[0].file_count, 157738);
    assert_eq!(libraries[0].failed_count, 7);
}

#[test]
fn missing_parent_is_not_created() {
    let temp = tempfile::tempdir().unwrap();
    let parent = temp.path().join("missing").join("nested");
    let result = open_existing_database(&parent.join("app.sqlite3"));
    assert!(
        !parent.exists(),
        "ordinary connection created parent directories"
    );
    assert!(result.is_err());
}

#[test]
fn missing_database_in_existing_parent_is_not_created() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("missing.sqlite3");
    let result = open_existing_database(&database_path);
    assert!(
        !database_path.exists(),
        "ordinary connection created a database"
    );
    assert!(result.is_err());
}

#[test]
fn future_database_is_rejected_without_wal_transition_or_schema_mutation() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("future.sqlite3");
    let connection = Connection::open(&database_path).unwrap();
    connection
        .execute_batch(
            "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
             INSERT INTO schema_migrations VALUES(9,'future');
             CREATE TABLE future_payload(value TEXT); INSERT INTO future_payload VALUES('preserve');",
        )
        .unwrap();
    drop(connection);
    assert_rejected_without_mutation(&database_path);
}

#[test]
fn existing_connection_retains_local_pragmas_and_read_write_access() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("app.sqlite3");
    drop(open_database(&database_path).unwrap());
    let connection = open_existing_database(&database_path).unwrap();
    for (pragma, expected) in [
        ("PRAGMA foreign_keys", 1),
        ("PRAGMA busy_timeout", 5000),
        ("PRAGMA synchronous", 1),
        ("PRAGMA query_only", 0),
        ("PRAGMA wal_autocheckpoint", 1000),
    ] {
        let actual: i64 = connection.query_row(pragma, [], |row| row.get(0)).unwrap();
        assert_eq!(actual, expected, "{pragma}");
    }
    assert!(connection.is_autocommit());
    assert!(
        !connection
            .db_config(rusqlite::config::DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE)
            .unwrap()
    );
    assert_eq!(connection.total_changes(), 0);
    connection
        .execute("INSERT INTO app_settings VALUES('test','{}','now')", [])
        .unwrap();
    assert!(
        connection
            .execute("INSERT INTO favorites VALUES(999,'orphan')", [])
            .is_err()
    );
}

#[test]
fn accepted_connections_retain_checkpoint_on_close_behavior() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("app.sqlite3");
    let wal_path = temp.path().join("app.sqlite3-wal");
    for bootstrap in [true, false] {
        let connection = if bootstrap {
            open_database(&database_path).unwrap()
        } else {
            open_existing_database(&database_path).unwrap()
        };
        connection
            .execute(
                "INSERT OR REPLACE INTO app_settings VALUES('persisted','{}','now')",
                [],
            )
            .unwrap();
        assert!(wal_path.exists());
        drop(connection);
        assert!(
            !wal_path.exists(),
            "accepted connection stopped checkpointing on close"
        );
        let reader =
            Connection::open_with_flags(&database_path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
                .unwrap();
        let value: String = reader
            .query_row(
                "SELECT value_json FROM app_settings WHERE key='persisted'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(value, "{}");
    }
}

#[test]
fn existing_connection_does_not_transition_delete_journal_mode() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("app.sqlite3");
    let connection = open_database(&database_path).unwrap();
    seed_library(&connection);
    connection
        .execute_batch("PRAGMA journal_mode=DELETE;")
        .unwrap();
    drop(connection);
    let before = fs::read(&database_path).unwrap();
    let connection = open_existing_database(&database_path).unwrap();
    let mode: String = connection
        .query_row("PRAGMA journal_mode", [], |row| row.get(0))
        .unwrap();
    assert_eq!(list_libraries(&connection).unwrap()[0].file_count, 157738);
    assert_eq!(
        search_audio_files(&connection, "metal", 20).unwrap().len(),
        1
    );
    drop(connection);
    assert_eq!(mode, "delete", "ordinary open requested a WAL transition");
    assert!(
        fs::read(&database_path).unwrap() == before,
        "hot open changed database bytes"
    );
    assert_eq!(fs::read_dir(temp.path()).unwrap().count(), 1);
}

#[test]
fn empty_and_foreign_databases_are_not_bootstrapped() {
    for schema in ["", "CREATE TABLE foreign_payload(value TEXT);"] {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("foreign.sqlite3");
        let connection = Connection::open(&database_path).unwrap();
        connection.execute_batch(schema).unwrap();
        drop(connection);
        assert_rejected_without_mutation(&database_path);
    }
}

#[test]
fn legacy_database_requires_explicit_bootstrap() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("legacy.sqlite3");
    let connection = Connection::open(&database_path).unwrap();
    connection
        .execute_batch(include_str!("../src/db/migrations/0001_initial.sql"))
        .unwrap();
    drop(connection);
    assert_rejected_without_mutation(&database_path);
}

#[test]
fn incomplete_head_schema_is_not_repaired() {
    for damage in [
        "DROP TABLE saved_searches;",
        "DROP INDEX idx_audio_files_available;",
        "DROP TRIGGER catalog_count_file_insert;",
        "ALTER TABLE libraries DROP COLUMN failed_count;",
        "DELETE FROM catalog_count_revisions;",
        "UPDATE catalog_count_revisions SET files_revision='bad';",
        "DELETE FROM schema_migrations WHERE version=3;",
        "UPDATE schema_migrations SET applied_at='' WHERE version=5;",
        "INSERT INTO schema_migrations VALUES(9,'future');",
        "DROP TRIGGER catalog_count_file_insert;
         CREATE TRIGGER catalog_count_file_insert AFTER INSERT ON audio_files BEGIN SELECT 1; END;",
        "DROP INDEX idx_audio_files_available;
         CREATE INDEX idx_audio_files_available ON audio_files(file_name);",
        "DROP TABLE schema_migrations;
         CREATE TABLE schema_migrations(version TEXT,applied_at TEXT);
         INSERT INTO schema_migrations VALUES('5','invalid');",
    ] {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("damaged.sqlite3");
        let connection = open_database(&database_path).unwrap();
        connection.execute_batch(damage).unwrap();
        drop(connection);
        assert_rejected_without_mutation(&database_path);
    }
}

#[test]
fn every_open_revalidates_the_file_instead_of_caching_path_readiness() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("app.sqlite3");
    drop(open_database(&database_path).unwrap());
    drop(open_existing_database(&database_path).unwrap());
    let editor = Connection::open(&database_path).unwrap();
    editor
        .execute("INSERT INTO schema_migrations VALUES(9,'future')", [])
        .unwrap();
    drop(editor);
    assert_rejected_without_mutation(&database_path);
    fs::remove_file(&database_path).unwrap();
    let result = open_existing_database(&database_path);
    assert!(!database_path.exists());
    assert!(result.is_err());
}

#[test]
fn malformed_bytes_are_not_replaced() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("bad.sqlite3");
    fs::write(&database_path, b"not a sqlite database").unwrap();
    assert_rejected_without_mutation(&database_path);
}

#[test]
fn missing_fts_shadow_tables_are_rejected_without_repair() {
    for table in [
        "audio_files_fts_data",
        "audio_files_fts_idx",
        "audio_files_fts_docsize",
        "audio_files_fts_config",
        "detail_fts_data",
        "detail_fts_idx",
        "detail_fts_docsize",
        "detail_fts_config",
        "detail_fts_content",
    ] {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("damaged.sqlite3");
        let connection = open_database(&database_path).unwrap();
        connection
            .execute_batch(&format!("DROP TABLE {table};"))
            .unwrap();
        drop(connection);
        assert_rejected_without_mutation(&database_path);
    }
}

#[test]
fn ordinary_commands_and_post_startup_lookup_never_bootstrap() {
    let commands = include_str!("../src/commands.rs")
        .split("#[cfg(test)]")
        .next()
        .unwrap();
    let setup = include_str!("../src/lib.rs");
    let state = include_str!("../src/state.rs");
    assert!(
        !commands.contains("open_database"),
        "ordinary command still bootstraps"
    );
    assert!(
        !setup.contains("db::open_database("),
        "post-startup lookup still bootstraps"
    );
    assert!(setup.contains("db::open_existing_database(&state.layout.database_path)"));
    assert_eq!(
        state
            .matches("open_database(&layout.database_path)")
            .count(),
        1
    );
}

#[test]
fn list_and_search_commands_dispatch_database_work_to_blocking_pool() {
    let commands = include_str!("../src/commands.rs")
        .split("#[cfg(test)]")
        .next()
        .unwrap();
    for name in ["list_libraries", "search_audio"] {
        let declaration = format!("pub async fn {name}(");
        let body = commands
            .split(&declaration)
            .nth(1)
            .unwrap_or_else(|| panic!("{name} is synchronous"));
        let body = body.split("#[tauri::command]").next().unwrap();
        assert!(body.contains("state.layout.database_path.clone()"));
        assert!(body.contains("tauri::async_runtime::spawn_blocking(move ||"));
        assert!(body.contains(&format!("{name}_from_database(")));
        assert!(body.contains(".await"));
    }
}

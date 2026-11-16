use sfx_desk_personal_core::db::open_database;

#[test]
fn migration_is_idempotent_and_enables_required_pragmas() {
    let temp = tempfile::tempdir().expect("temp directory");
    let database_path = temp.path().join("app.sqlite3");

    let connection = open_database(&database_path).expect("first open");
    drop(connection);
    let connection = open_database(&database_path).expect("second open");

    let foreign_keys: i64 = connection
        .query_row("PRAGMA foreign_keys", [], |row| row.get(0))
        .expect("foreign key pragma");
    let journal_mode: String = connection
        .query_row("PRAGMA journal_mode", [], |row| row.get(0))
        .expect("journal mode pragma");
    let busy_timeout: i64 = connection
        .query_row("PRAGMA busy_timeout", [], |row| row.get(0))
        .expect("busy timeout pragma");

    assert_eq!(foreign_keys, 1);
    assert_eq!(journal_mode.to_lowercase(), "wal");
    assert!(busy_timeout >= 5_000);
    let synchronous: i64 = connection
        .query_row("PRAGMA synchronous", [], |row| row.get(0))
        .unwrap();
    assert_eq!(synchronous, 1);
    assert!(
        !connection
            .db_config(rusqlite::config::DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE)
            .unwrap()
    );
    let versions: Vec<i64> = connection
        .prepare("SELECT version FROM schema_migrations ORDER BY version")
        .unwrap()
        .query_map([], |row| row.get(0))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(versions, vec![1, 2, 3, 4, 5, 6, 7, 8]);

    for table in [
        "schema_migrations",
        "libraries",
        "audio_files",
        "audio_files_fts",
        "ingest_tasks",
        "ingest_items",
        "vector_generations",
        "component_state",
        "scan_failures",
        "app_settings",
        "preview_cache",
        "export_jobs",
    ] {
        let exists: i64 = connection
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE name = ?1)",
                [table],
                |row| row.get(0),
            )
            .expect("schema lookup");
        assert_eq!(exists, 1, "missing table {table}");
    }
}

fn schema_snapshot(connection: &rusqlite::Connection) -> Vec<(String, String, Option<String>)> {
    connection
        .prepare("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name")
        .unwrap()
        .query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap()
}

#[test]
fn bootstrap_rejects_future_and_foreign_databases_before_any_mutation() {
    for schema in [
        "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,applied_at TEXT NOT NULL);
         INSERT INTO schema_migrations VALUES(99,'future');",
        "CREATE TABLE unrelated(value TEXT); INSERT INTO unrelated VALUES('preserve');",
        "CREATE TABLE schema_migrations(version TEXT,applied_at TEXT);
         INSERT INTO schema_migrations VALUES('broken','preserve');",
    ] {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("foreign.sqlite3");
        let connection = rusqlite::Connection::open(&database_path).unwrap();
        connection.execute_batch(schema).unwrap();
        drop(connection);
        let before = std::fs::read(&database_path).unwrap();
        let result = open_database(&database_path);
        let rejected = result.is_err();
        drop(result);
        assert!(
            std::fs::read(&database_path).unwrap() == before,
            "bootstrap mutated unsupported input"
        );
        assert!(rejected);
    }
}

#[test]
fn bootstrap_upgrades_each_legacy_version_and_preserves_rows() {
    let desktop_schema = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");
    for version in 1..=7 {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("legacy.sqlite3");
        let connection = rusqlite::Connection::open(&database_path).unwrap();
        connection
            .execute_batch(include_str!("../src/db/migrations/0001_initial.sql"))
            .unwrap();
        if version > 1 {
            let marker = format!("VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));");
            let end = desktop_schema.find(&marker).unwrap() + marker.len();
            connection.execute_batch(&desktop_schema[..end]).unwrap();
        }
        connection.execute_batch("UPDATE schema_migrations SET applied_at='original';
            INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('kept','Kept','E:/synthetic','original','original');").unwrap();
        drop(connection);
        let connection = open_database(&database_path).unwrap();
        let head: i64 = connection
            .query_row("SELECT max(version) FROM schema_migrations", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(head, 8);
        let original_versions: i64 = connection
            .query_row(
                "SELECT count(*) FROM schema_migrations WHERE applied_at='original'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(original_versions, version);
        let name: String = connection
            .query_row("SELECT name FROM libraries WHERE id='kept'", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(name, "Kept");
        let snapshot = schema_snapshot(&connection);
        drop(connection);
        let connection = open_database(&database_path).unwrap();
        assert_eq!(schema_snapshot(&connection), snapshot);
    }
}

#[test]
fn migration_failure_rolls_back_both_scripts_and_version_records() {
    let temp = tempfile::tempdir().unwrap();
    let database_path = temp.path().join("legacy.sqlite3");
    let connection = rusqlite::Connection::open(&database_path).unwrap();
    connection
        .execute_batch(include_str!("../src/db/migrations/0001_initial.sql"))
        .unwrap();
    connection
        .execute_batch(
            "CREATE TRIGGER reject_head BEFORE INSERT ON schema_migrations WHEN new.version=5
         BEGIN SELECT RAISE(ABORT,'synthetic migration failure'); END;",
        )
        .unwrap();
    let before = schema_snapshot(&connection);
    drop(connection);
    let error = open_database(&database_path).unwrap_err();
    assert!(
        error.to_string().contains("synthetic migration failure"),
        "{error}"
    );
    let connection = rusqlite::Connection::open(&database_path).unwrap();
    assert!(
        schema_snapshot(&connection) == before,
        "partial migration survived failure"
    );
    let versions: Vec<i64> = connection
        .prepare("SELECT version FROM schema_migrations ORDER BY version")
        .unwrap()
        .query_map([], |row| row.get(0))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(versions, vec![1]);
    connection
        .execute_batch("DROP TRIGGER reject_head;")
        .unwrap();
    drop(connection);
    assert!(open_database(&database_path).is_ok());
}

#[test]
fn startup_initializes_head_and_rejects_future_version_without_repair() {
    let temp = tempfile::tempdir().unwrap();
    #[cfg(feature = "portable-distribution")]
    for relative in [
        "resources/worker/sfx-worker.exe",
        "resources/webview2/msedgewebview2.exe",
    ] {
        let path = temp.path().join(relative);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, b"marker, never executed").unwrap();
    }
    let executable = temp.path().join("never-launched.exe");
    let data_root = temp.path().join("data");
    let state =
        sfx_desk_personal_core::state::AppState::initialize(&executable, Some(&data_root)).unwrap();
    let database_path = state.layout.database_path.clone();
    drop(state);
    let connection = rusqlite::Connection::open(&database_path).unwrap();
    let head: i64 = connection
        .query_row("SELECT max(version) FROM schema_migrations", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(head, 8);
    connection
        .execute_batch(
            "INSERT INTO schema_migrations VALUES(9,'future'); PRAGMA journal_mode=DELETE;",
        )
        .unwrap();
    drop(connection);
    let before = std::fs::read(&database_path).unwrap();
    let result = sfx_desk_personal_core::state::AppState::initialize(&executable, Some(&data_root));
    let rejected = result.is_err();
    drop(result);
    assert!(
        std::fs::read(&database_path).unwrap() == before,
        "startup mutated future database"
    );
    assert!(rejected);
}

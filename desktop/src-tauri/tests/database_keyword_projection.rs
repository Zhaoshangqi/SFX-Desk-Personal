use rusqlite::Connection;
use sfx_desk_personal_core::db::{open_database, open_existing_database};
use std::{collections::BTreeMap, path::Path, process::Command};

const INITIAL: &str = include_str!("../src/db/migrations/0001_initial.sql");
const SHARED: &str = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");

fn legacy(path: &Path) -> Connection {
    let connection = Connection::open(path).unwrap();
    connection.execute_batch(INITIAL).unwrap();
    let marker = "VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));";
    connection
        .execute_batch(&SHARED[..SHARED.find(marker).unwrap() + marker.len()])
        .unwrap();
    seed(&connection);
    connection
        .execute_batch(
            "INSERT INTO audio_details(file_id,description) VALUES(1,'kept');
        UPDATE schema_migrations SET applied_at='kept';",
        )
        .unwrap();
    connection
}

fn seed(connection: &Connection) {
    connection.execute_batch("INSERT INTO libraries(id,name,root_path,created_at,updated_at)
        VALUES('owned','Owned','E:/owned-synthetic','kept','kept');
        INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
        VALUES(1,'owned','E:/owned-synthetic/1.wav','1.wav','1','wav','E:/owned-synthetic',10,1,'kept'),
        (2,'owned','E:/owned-synthetic/2.wav','2.wav','2','wav','E:/owned-synthetic',20,2,'kept'),
        (3,'owned','E:/owned-synthetic/3.wav','3.wav','3','wav','E:/owned-synthetic',30,3,'kept');").unwrap();
}

fn tokens(connection: &Connection) -> BTreeMap<i64, Vec<u8>> {
    connection
        .prepare("SELECT file_id,revision FROM catalog_keyword_revisions")
        .unwrap()
        .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap()
}

fn schema(connection: &Connection) -> Vec<(String, String, Option<String>)> {
    connection
        .prepare("SELECT type,name,sql FROM sqlite_schema ORDER BY type,name")
        .unwrap()
        .query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap()
}

fn previous_tokens(connection: &Connection) -> (Vec<u8>, Vec<u8>, Vec<u8>) {
    connection
        .query_row(
            "SELECT files_revision,vectors_revision,revision
        FROM catalog_count_revisions CROSS JOIN catalog_identity_revisions",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .unwrap()
}

fn head(connection: &Connection) -> i64 {
    connection
        .query_row("SELECT max(version) FROM schema_migrations", [], |row| {
            row.get(0)
        })
        .unwrap()
}

#[test]
fn populated_six_upgrades_once_and_preserves_prior_tokens_and_metadata() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("owned.sqlite3");
    let connection = legacy(&path);
    let old_tokens = previous_tokens(&connection);
    drop(connection);
    assert!(open_existing_database(&path).is_err());
    let upgraded = open_database(&path).unwrap();
    assert_eq!(head(&upgraded), 8);
    let revisions = tokens(&upgraded);
    assert_eq!(revisions.len(), 3);
    assert!(revisions.values().all(|revision| revision.len() == 16));
    assert_ne!(revisions[&1], revisions[&2]);
    assert_eq!(previous_tokens(&upgraded), old_tokens);
    assert_eq!(
        upgraded
            .query_row(
                "SELECT description FROM audio_details WHERE file_id=1",
                [],
                |row| row.get::<_, String>(0)
            )
            .unwrap(),
        "kept"
    );
    drop(upgraded);
    let reopened = open_database(&path).unwrap();
    assert_eq!(tokens(&reopened), revisions);
    assert_eq!(reopened.total_changes(), 0);
    reopened
        .execute("DELETE FROM catalog_keyword_revisions WHERE file_id=2", [])
        .unwrap();
    let missing = tokens(&reopened);
    drop(reopened);
    for connection in [
        open_database(&path).unwrap(),
        open_existing_database(&path).unwrap(),
    ] {
        assert_eq!(tokens(&connection), missing);
        assert_eq!(connection.total_changes(), 0);
    }
}

#[test]
fn native_and_python_share_the_complete_canonical_schema() {
    let directory = tempfile::tempdir().unwrap();
    let native = open_database(&directory.path().join("native.sqlite3")).unwrap();
    assert_eq!(head(&native), 8);
    let path = directory.path().join("python.sqlite3");
    drop(legacy(&path));
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let python = if cfg!(windows) {
        root.join(".venv/Scripts/python.exe")
    } else {
        root.join(".venv/bin/python")
    };
    let output = Command::new(python).arg("-B").arg("-c")
        .arg("import sys; from pathlib import Path; from sfx_model_kit.desktop_store import initialize; initialize(Path(sys.argv[1]))")
        .arg(&path).env("PYTHONPATH", root.join("src")).current_dir(root).output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let python_database = open_existing_database(&path).unwrap();
    assert_eq!(schema(&native), schema(&python_database));
    assert_eq!(tokens(&python_database).len(), 3);
}

#[test]
fn broad_file_updates_cover_every_rowid_alias_and_replace() {
    for recursive in [0, 1] {
        for alias in ["id", "rowid", "_rowid_", "oid"] {
            let directory = tempfile::tempdir().unwrap();
            let connection = open_database(&directory.path().join("owned.sqlite3")).unwrap();
            seed(&connection);
            connection
                .execute_batch(&format!("PRAGMA recursive_triggers={recursive}"))
                .unwrap();
            let before = tokens(&connection);
            connection
                .execute_batch(&format!("UPDATE audio_files SET {alias}=4 WHERE id=1"))
                .unwrap();
            let moved = tokens(&connection);
            assert_eq!(moved.keys().copied().collect::<Vec<_>>(), vec![2, 3, 4]);
            assert_ne!(moved[&4], before[&1]);
            connection
                .execute_batch(&format!(
                    "UPDATE OR REPLACE audio_files SET {alias}=2 WHERE id=4"
                ))
                .unwrap();
            let replaced = tokens(&connection);
            assert_eq!(replaced.keys().copied().collect::<Vec<_>>(), vec![2, 3]);
            assert_ne!(replaced[&2], before[&2]);
            assert_ne!(replaced[&2], moved[&4]);
            assert_eq!(replaced[&3], before[&3]);
        }
    }
}

#[test]
fn broad_details_updates_cover_alias_movement_replace_and_missing_details() {
    for recursive in [0, 1] {
        for alias in ["file_id", "rowid", "_rowid_", "oid"] {
            let directory = tempfile::tempdir().unwrap();
            let connection = open_database(&directory.path().join("owned.sqlite3")).unwrap();
            seed(&connection);
            connection
                .execute_batch(&format!("PRAGMA recursive_triggers={recursive}"))
                .unwrap();
            let absent = tokens(&connection);
            connection
                .execute_batch("INSERT INTO audio_details(file_id) VALUES(1),(2)")
                .unwrap();
            let inserted = tokens(&connection);
            assert_ne!(inserted[&1], absent[&1]);
            connection
                .execute_batch(&format!(
                    "UPDATE audio_details SET {alias}=3 WHERE file_id=1"
                ))
                .unwrap();
            let moved = tokens(&connection);
            assert_ne!(moved[&1], inserted[&1]);
            assert_ne!(moved[&3], inserted[&3]);
            assert_eq!(moved[&2], inserted[&2]);
            connection
                .execute_batch(&format!(
                    "UPDATE OR REPLACE audio_details SET {alias}=2 WHERE file_id=3"
                ))
                .unwrap();
            let replaced = tokens(&connection);
            assert_ne!(replaced[&2], moved[&2]);
            assert_ne!(replaced[&3], moved[&3]);
            connection
                .execute_batch("DELETE FROM audio_details WHERE file_id=2")
                .unwrap();
            assert_ne!(tokens(&connection)[&2], replaced[&2]);
        }
    }
}

#[test]
fn metadata_rotates_only_projection_tokens_and_noops_are_ignored() {
    let directory = tempfile::tempdir().unwrap();
    let connection = open_database(&directory.path().join("owned.sqlite3")).unwrap();
    seed(&connection);
    connection
        .execute_batch("INSERT INTO audio_details(file_id) VALUES(1)")
        .unwrap();
    let before = tokens(&connection);
    let old_tokens = previous_tokens(&connection);
    connection.execute_batch("UPDATE audio_files SET available=0,file_name=file_name;
        UPDATE audio_details SET description=description,metadata_json=metadata_json,
        duration_ms=20,channels=2,sample_rate=48000,ucs_catid='ignored',vendor='ignored',ucs_confidence=0.5;
        INSERT INTO favorites VALUES(1,'ignored');").unwrap();
    assert_eq!(tokens(&connection), before);
    for column in [
        "metadata_json",
        "description",
        "keywords",
        "ucs_category",
        "ucs_subcategory",
    ] {
        let before = tokens(&connection);
        connection
            .execute_batch(&format!(
                "UPDATE audio_details SET {column}='changed' WHERE file_id=1"
            ))
            .unwrap();
        assert_ne!(tokens(&connection)[&1], before[&1]);
        assert_eq!(tokens(&connection)[&2], before[&2]);
    }
    let before = tokens(&connection);
    connection
        .execute_batch("UPDATE audio_files SET file_name='changed' WHERE id=1")
        .unwrap();
    assert_ne!(tokens(&connection)[&1], before[&1]);
    assert_eq!(previous_tokens(&connection), old_tokens);
}

#[test]
fn replace_foreign_key_cascade_and_rollback_preserve_joined_revision_contract() {
    for recursive in [0, 1] {
        let directory = tempfile::tempdir().unwrap();
        let connection = open_database(&directory.path().join("owned.sqlite3")).unwrap();
        seed(&connection);
        connection
            .execute_batch(&format!(
                "PRAGMA recursive_triggers={recursive};
            INSERT INTO audio_details(file_id) VALUES(1);"
            ))
            .unwrap();
        let before = tokens(&connection);
        connection
            .execute_batch("BEGIN; INSERT OR REPLACE INTO audio_details(file_id) VALUES(1)")
            .unwrap();
        let changed = tokens(&connection);
        assert_ne!(changed[&1], before[&1]);
        connection
            .execute_batch(
                "SAVEPOINT nested;
            INSERT OR REPLACE INTO audio_files SELECT * FROM audio_files WHERE id=1;",
            )
            .unwrap();
        assert_ne!(tokens(&connection)[&1], changed[&1]);
        connection.execute_batch("ROLLBACK TO nested").unwrap();
        assert_eq!(tokens(&connection), changed);
        connection.execute_batch("ROLLBACK").unwrap();
        assert_eq!(tokens(&connection), before);
        connection.execute_batch("INSERT OR REPLACE INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
            SELECT 4,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at FROM audio_files WHERE id=1").unwrap();
        assert_eq!(
            tokens(&connection).keys().copied().collect::<Vec<_>>(),
            vec![2, 3, 4]
        );
        connection
            .execute_batch("DELETE FROM libraries WHERE id='owned'")
            .unwrap();
        assert!(tokens(&connection).is_empty());
        assert!(
            !connection
                .prepare("PRAGMA foreign_key_check")
                .unwrap()
                .exists([])
                .unwrap()
        );
    }
}

#[test]
fn failed_v7_backfill_or_version_record_rolls_back_all_new_objects() {
    for failure in ["version", "backfill", "coverage"] {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("owned.sqlite3");
        let connection = legacy(&path);
        if failure == "version" {
            connection
                .execute_batch(
                    "CREATE TRIGGER reject_seven BEFORE INSERT ON schema_migrations
                WHEN new.version=7 BEGIN SELECT RAISE(ABORT,'owned v7 failure'); END;",
                )
                .unwrap();
        } else {
            let start = SHARED
                .find("CREATE TABLE IF NOT EXISTS catalog_keyword_revisions")
                .expect("v7 table");
            let end = start + SHARED[start..].find(';').unwrap() + 1;
            connection.execute_batch(&SHARED[start..end]).unwrap();
            let action = if failure == "backfill" {
                "ABORT,'owned v7 failure'"
            } else {
                "IGNORE"
            };
            connection
                .execute_batch(&format!(
                    "CREATE TRIGGER reject_backfill BEFORE INSERT ON catalog_keyword_revisions
                BEGIN SELECT RAISE({action}); END;"
                ))
                .unwrap();
        }
        let before_schema = schema(&connection);
        let before_tokens = previous_tokens(&connection);
        drop(connection);
        let error = open_database(&path).unwrap_err();
        assert!(
            error.to_string().contains(if failure == "coverage" {
                "backfill"
            } else {
                "owned v7 failure"
            }),
            "{error}"
        );
        let rejected = Connection::open(&path).unwrap();
        assert_eq!(head(&rejected), 6);
        assert_eq!(schema(&rejected), before_schema);
        assert_eq!(previous_tokens(&rejected), before_tokens);
    }
}

#[test]
fn malformed_head_objects_and_future_history_are_rejected_without_repair() {
    for mutation in [
        "DROP TRIGGER catalog_keyword_file_update",
        "DROP TABLE catalog_keyword_revisions",
        "INSERT INTO schema_migrations VALUES(9,'future')",
        "DELETE FROM schema_migrations WHERE version=3",
        "UPDATE schema_migrations SET applied_at='' WHERE version=7",
    ] {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("owned.sqlite3");
        let connection = open_database(&path).unwrap();
        assert_eq!(head(&connection), 8);
        connection.execute_batch(mutation).unwrap();
        drop(connection);
        let before = std::fs::read(&path).unwrap();
        assert!(open_database(&path).is_err());
        assert!(open_existing_database(&path).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), before);
    }
}

#[test]
fn kp02_worker_canonical_v1_matches_the_native_migration_bytes() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let canonical = root.join("src/sfx_model_kit/desktop_initial_schema.sql");
    assert!(
        canonical.is_file(),
        "worker-local canonical v1 resource is missing"
    );
    assert_eq!(std::fs::read(canonical).unwrap(), INITIAL.as_bytes());
}

#[test]
fn kp02_native_rejects_the_python_v1_damage_matrix_without_writing() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    let python = if cfg!(windows) {
        root.join(".venv/Scripts/python.exe")
    } else {
        root.join(".venv/bin/python")
    };
    let output = Command::new(python).arg("-B").arg("-c")
        .arg("import json,runpy; print(json.dumps(runpy.run_path('tests/test_keyword_projection_schema.py')['KP02_DAMAGE']))")
        .env("PYTHONPATH", root.join("src")).current_dir(root).output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let damage_cases: Vec<(String, String)> = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(damage_cases.len(), 26);
    for version in [6, 7, 8] {
        for journal in ["delete", "wal"] {
            for (label, damage) in &damage_cases {
                let directory = tempfile::tempdir().unwrap();
                let source = directory.path().join("owned-source.sqlite3");
                let target = directory.path().join("owned-target.sqlite3");
                let target_wal = directory.path().join("owned-target.sqlite3-wal");
                let anchor = Connection::open(&source).unwrap();
                anchor.execute_batch("BEGIN").unwrap();
                anchor.execute_batch(INITIAL).unwrap();
                let marker = format!("VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));");
                anchor
                    .execute_batch(&SHARED[..SHARED.find(&marker).unwrap() + marker.len()])
                    .unwrap();
                seed(&anchor);
                anchor
                    .execute_batch("UPDATE schema_migrations SET applied_at='kept'; COMMIT")
                    .unwrap();
                if journal == "wal" {
                    anchor.execute_batch("PRAGMA journal_mode=WAL; PRAGMA wal_checkpoint(TRUNCATE); PRAGMA wal_autocheckpoint=0;").unwrap();
                }
                anchor.execute_batch(damage).unwrap();
                let expected_history: Vec<(i64, String)> = anchor
                    .prepare("SELECT version,applied_at FROM schema_migrations ORDER BY version")
                    .unwrap()
                    .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
                    .unwrap()
                    .collect::<Result<_, _>>()
                    .unwrap();
                std::fs::copy(&source, &target).unwrap();
                if journal == "wal" {
                    std::fs::copy(
                        directory.path().join("owned-source.sqlite3-wal"),
                        &target_wal,
                    )
                    .unwrap();
                }
                let before_database = std::fs::read(&target).unwrap();
                let before_wal = std::fs::read(&target_wal).ok();
                for startup in [true, false] {
                    let result = if startup {
                        open_database(&target)
                    } else {
                        open_existing_database(&target)
                    };
                    assert!(
                        result.is_err(),
                        "accepted {label}: schema{version}, {journal}, startup={startup}"
                    );
                    drop(result);
                    assert_eq!(
                        std::fs::read(&target).unwrap(),
                        before_database,
                        "{label}: database changed"
                    );
                    assert_eq!(
                        std::fs::read(&target_wal).ok(),
                        before_wal,
                        "{label}: WAL changed"
                    );
                }
                let reader = Connection::open_with_flags(
                    &target,
                    rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
                )
                .unwrap();
                let history: Vec<(i64, String)> = reader
                    .prepare("SELECT version,applied_at FROM schema_migrations ORDER BY version")
                    .unwrap()
                    .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
                    .unwrap()
                    .collect::<Result<_, _>>()
                    .unwrap();
                assert_eq!(history, expected_history, "{label}: history changed");
            }
        }
    }
}

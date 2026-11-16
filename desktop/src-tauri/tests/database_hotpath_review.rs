use std::{collections::BTreeMap, fs, path::Path};

use rusqlite::{Connection, types::Value};
use sfx_desk_personal_core::{
    db::{open_database, open_existing_database},
    library::search_audio_files,
};

const INITIAL_SCHEMA: &str = include_str!("../src/db/migrations/0001_initial.sql");
const DESKTOP_SCHEMA: &str = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");

fn assert_future_wal_rejection_preserves_files(bootstrap: bool) {
    let temp = tempfile::tempdir().unwrap();
    let source = temp.path().join("source.sqlite3");
    let target = temp.path().join("future.sqlite3");
    let target_wal = temp.path().join("future.sqlite3-wal");
    let anchor = open_database(&source).unwrap();
    anchor
        .execute_batch(
            "PRAGMA wal_checkpoint(TRUNCATE);
             PRAGMA wal_autocheckpoint=0;
             INSERT INTO schema_migrations VALUES(9,'future');
             INSERT INTO app_settings VALUES('future-payload','{\"keep\":true}','before');",
        )
        .unwrap();
    fs::copy(&source, &target).unwrap();
    fs::copy(temp.path().join("source.sqlite3-wal"), &target_wal).unwrap();
    let before_database = fs::read(&target).unwrap();
    let before_wal = fs::read(&target_wal).unwrap();
    assert!(before_wal.len() > 32);
    let result = if bootstrap {
        open_database(&target)
    } else {
        open_existing_database(&target)
    };
    let error = result.unwrap_err();
    assert!(error.to_string().contains("future"), "{error}");
    let database_unchanged = fs::read(&target).unwrap() == before_database;
    let wal_unchanged = fs::read(&target_wal).is_ok_and(|contents| contents == before_wal);
    assert!(
        database_unchanged && wal_unchanged,
        "failed future open changed persistent files: bootstrap={bootstrap}, database_unchanged={database_unchanged}, wal_unchanged={wal_unchanged}"
    );
}

#[test]
fn startup_rejection_does_not_checkpoint_a_future_database_wal() {
    assert_future_wal_rejection_preserves_files(true);
}

#[test]
fn ordinary_rejection_does_not_checkpoint_a_future_database_wal() {
    assert_future_wal_rejection_preserves_files(false);
}

fn create_legacy_database(path: &Path, version: i64) -> Connection {
    let connection = Connection::open(path).unwrap();
    connection.execute_batch("PRAGMA foreign_keys=ON;").unwrap();
    connection.execute_batch(INITIAL_SCHEMA).unwrap();
    if version >= 2 {
        let marker = format!("VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));");
        let end = DESKTOP_SCHEMA.find(&marker).unwrap() + marker.len();
        connection.execute_batch(&DESKTOP_SCHEMA[..end]).unwrap();
    }
    connection
        .execute_batch(
            "INSERT INTO libraries(id,name,root_path,file_count,failed_count,created_at,updated_at)
             VALUES('library','Library','E:/synthetic-review',157738,7,'before','before');
             INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
             VALUES(42,'library','E:/synthetic-review/metal.wav','metal.wav','metal','wav','E:/synthetic-review',12345,123456789,'before');
             INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at,activated_at)
             VALUES('generation','library','clap-lora-v3',512,'active',1,'E:/synthetic-review/vectors.bin','E:/synthetic-review/ids.txt','before','before');
             INSERT INTO component_state VALUES(42,'audio','done','encoder','generation','before','later',NULL);
             INSERT INTO app_settings VALUES('review','{\"nested\":{\"value\":\"keep\"}}','before');
             INSERT INTO ingest_tasks(id,library_id,state,created_at,updated_at) VALUES('task','library','done','before','before');
             INSERT INTO ingest_items(task_id,path,state,error_code) VALUES('task','E:/synthetic-review/metal.wav','done',NULL);
             INSERT INTO scan_failures(library_id,path,error_code,error_message,created_at) VALUES('library','missing.wav','missing','keep','before');
             INSERT INTO preview_cache VALUES('preview','metal.wav','preview.wav',123,'before','before');
             INSERT INTO export_jobs VALUES('export','done','E:/synthetic-review/export',1,NULL,'before','before');",
        )
        .unwrap();
    if version >= 2 {
        connection
            .execute_batch(
                "INSERT INTO audio_details(file_id,description,keywords,ucs_catid,metadata_json)
                 VALUES(42,'metal door','impact hinge','DOOR','{\"unicode\":\"保留\"}');
                 INSERT INTO detail_fts(rowid,file_name,description,keywords,category,path)
                 VALUES(42,'metal.wav','metal door','hinge','DOOR','E:/synthetic-review/metal.wav');
                 INSERT INTO vector_rows VALUES('generation',0,42);
                 INSERT INTO favorites VALUES(42,'保留 favorite');
                 INSERT INTO file_tags VALUES(42,'tag one');
                 INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('job','library','done','before');
                 INSERT INTO path_aliases VALUES('library','E:/old','E:/synthetic-review');
                 INSERT INTO search_history VALUES('metal','keyword','before');
                 INSERT INTO saved_searches VALUES('saved','{\"query\":\"metal\",\"sort\":\"name_desc\"}');",
            )
            .unwrap();
    }
    if version >= 3 {
        connection
            .execute_batch(
                "INSERT INTO collections VALUES('folder',NULL,'folder','Folder','保留',3,7,'before');
                 INSERT INTO collections VALUES('playlist','folder','playlist','Playlist','kept',4,9,'before');
                 INSERT INTO playlist_items VALUES('playlist',42,8);
                 INSERT INTO library_favorites VALUES('library');
                 INSERT INTO interaction_history(file_id,action,used_at) VALUES(42,'preview','before');
                 INSERT INTO user_search_history VALUES('signature','{\"query\":\"metal\"}','before');",
            )
            .unwrap();
    }
    connection
}

fn rows(connection: &Connection, table: &str) -> Vec<Vec<Value>> {
    let query = format!("SELECT * FROM \"{table}\"");
    let columns = connection.prepare(&query).unwrap().column_count();
    let ordering = (1..=columns)
        .map(|column| column.to_string())
        .collect::<Vec<_>>()
        .join(",");
    let mut statement = connection
        .prepare(&format!("{query} ORDER BY {ordering}"))
        .unwrap();
    statement
        .query_map([], |row| {
            (0..columns)
                .map(|column| row.get(column))
                .collect::<rusqlite::Result<Vec<Value>>>()
        })
        .unwrap()
        .collect::<rusqlite::Result<_>>()
        .unwrap()
}

fn table_snapshot(connection: &Connection) -> BTreeMap<String, Vec<Vec<Value>>> {
    let tables = connection
        .prepare(
            "SELECT name FROM sqlite_schema WHERE type='table'
             AND name != 'schema_migrations'
             ORDER BY name",
        )
        .unwrap()
        .query_map([], |row| row.get::<_, String>(0))
        .unwrap()
        .collect::<rusqlite::Result<Vec<_>>>()
        .unwrap();
    tables
        .into_iter()
        .map(|table| {
            let values = rows(connection, &table);
            (table, values)
        })
        .collect()
}

#[test]
fn populated_legacy_upgrades_preserve_all_existing_rows_and_search_indexes() {
    for version in 1..=4 {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("legacy.sqlite3");
        let legacy = create_legacy_database(&path, version);
        let before = table_snapshot(&legacy);
        drop(legacy);
        for attempt in 0..2 {
            let upgraded = open_database(&path).unwrap();
            for (table, expected) in &before {
                assert!(
                    rows(&upgraded, table) == *expected,
                    "legacy version {version}, startup attempt {attempt}, table {table} changed"
                );
            }
            assert!(
                !upgraded
                    .prepare("PRAGMA foreign_key_check")
                    .unwrap()
                    .exists([])
                    .unwrap()
            );
            assert_eq!(
                search_audio_files(&upgraded, "metal", 20).unwrap()[0].id,
                42
            );
            if version >= 2 {
                let detail_id: i64 = upgraded
                    .query_row(
                        "SELECT rowid FROM detail_fts WHERE detail_fts MATCH 'hinge'",
                        [],
                        |row| row.get(0),
                    )
                    .unwrap();
                assert_eq!(detail_id, 42);
            }
            drop(upgraded);
            drop(open_existing_database(&path).unwrap());
        }
    }
}

#[test]
fn failed_populated_upgrade_preserves_user_rows_and_legacy_version() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("legacy.sqlite3");
    let legacy = create_legacy_database(&path, 4);
    legacy
        .execute_batch(
            "CREATE TRIGGER reject_review_upgrade BEFORE INSERT ON schema_migrations
             WHEN new.version=5 BEGIN SELECT RAISE(ABORT,'review rollback'); END;",
        )
        .unwrap();
    let before = table_snapshot(&legacy);
    drop(legacy);
    let error = open_database(&path).unwrap_err();
    assert!(error.to_string().contains("review rollback"), "{error}");
    let failed = Connection::open(&path).unwrap();
    assert!(
        table_snapshot(&failed) == before,
        "failed upgrade changed legacy rows"
    );
    let version: i64 = failed
        .query_row("SELECT max(version) FROM schema_migrations", [], |row| {
            row.get(0)
        })
        .unwrap();
    assert_eq!(version, 4);
    assert_eq!(search_audio_files(&failed, "metal", 20).unwrap()[0].id, 42);
}

#[test]
fn hot_validation_uses_committed_schema_while_writer_upgrades_to_future() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("app.sqlite3");
    let writer = open_database(&path).unwrap();
    writer
        .execute_batch("BEGIN IMMEDIATE; INSERT INTO schema_migrations VALUES(9,'future');")
        .unwrap();
    let result = open_existing_database(&path);
    assert!(!writer.is_autocommit());
    assert!(
        result.is_ok(),
        "uncommitted future version leaked into validation"
    );
    drop(result);
    writer.execute_batch("COMMIT;").unwrap();
    assert!(
        open_existing_database(&path)
            .unwrap_err()
            .to_string()
            .contains("future")
    );
}

#[test]
fn vacuumed_head_database_remains_compatible() {
    let temp = tempfile::tempdir().unwrap();
    let source = temp.path().join("source.sqlite3");
    let target = temp.path().join("vacuumed.sqlite3");
    let connection = open_database(&source).unwrap();
    connection
        .execute("VACUUM INTO ?1", [target.to_str().unwrap()])
        .unwrap();
    drop(open_existing_database(&target).unwrap());
    drop(open_database(&target).unwrap());
}

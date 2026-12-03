use std::{collections::HashMap, path::Path};

use rusqlite::{Connection, OpenFlags, TransactionBehavior, config::DbConfig};

const INITIAL_MIGRATION: &str = include_str!("migrations/0001_initial.sql");
const DESKTOP_MIGRATIONS: &str = include_str!("../../../../src/sfx_model_kit/desktop_schema.sql");
const SCHEMA_HEAD: i64 = 8;

pub fn open_database(path: &Path) -> rusqlite::Result<Connection> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|error| rusqlite::Error::ToSqlConversionFailure(Box::new(error)))?;
    }

    let mut connection = Connection::open(path)?;
    configure_connection(&connection)?;
    {
        let transaction = connection.transaction()?;
        validate_schema(&transaction, true)?;
        transaction.commit()?;
    }
    {
        let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let version = validate_schema(&transaction, true)?;
        if version < SCHEMA_HEAD {
            if version == 0 {
                transaction.execute_batch(INITIAL_MIGRATION)?;
            }
            let mut start = 0;
            for migration_version in 2..=SCHEMA_HEAD {
                let marker =
                    format!("VALUES({migration_version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));");
                let end = DESKTOP_MIGRATIONS
                    .find(&marker)
                    .expect("bundled migration marker")
                    + marker.len();
                if migration_version > version {
                    transaction.execute_batch(&DESKTOP_MIGRATIONS[start..end])?;
                }
                start = end;
            }
            if version < 7 {
                let complete: bool = transaction.query_row(
                    "SELECT NOT EXISTS(
                    SELECT 1 FROM audio_files AS files
                    LEFT JOIN catalog_keyword_revisions AS revisions ON revisions.file_id=files.id
                    WHERE revisions.file_id IS NULL OR typeof(revisions.revision)<>'blob'
                        OR length(revisions.revision)<>16)
                 AND NOT EXISTS(
                    SELECT 1 FROM catalog_keyword_revisions AS revisions
                    LEFT JOIN audio_files AS files ON files.id=revisions.file_id
                    WHERE files.id IS NULL)",
                    [],
                    |row| row.get(0),
                )?;
                if !complete {
                    return Err(schema_error("Incomplete keyword revision backfill"));
                }
            }
        }
        validate_schema(&transaction, false)?;
        transaction.commit()?;
    }
    connection.execute_batch("PRAGMA journal_mode=WAL;")?;
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, false)?;
    Ok(connection)
}

pub fn open_existing_database(path: &Path) -> rusqlite::Result<Connection> {
    if !path.is_file() {
        return Err(rusqlite::Error::SqliteFailure(
            rusqlite::ffi::Error::new(rusqlite::ffi::SQLITE_CANTOPEN),
            Some(format!(
                "Existing database file is required: {}",
                path.display()
            )),
        ));
    }
    let mut connection = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    configure_connection(&connection)?;
    {
        let transaction = connection.transaction()?;
        validate_schema(&transaction, false)?;
        transaction.commit()?;
    }
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, false)?;
    Ok(connection)
}

pub(crate) fn open_catalog_reader(path: &Path) -> rusqlite::Result<Connection> {
    let connection = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, true)?;
    validate_schema(&connection, false)?;
    Ok(connection)
}

fn configure_connection(connection: &Connection) -> rusqlite::Result<()> {
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, true)?;
    connection.execute_batch(
        "PRAGMA foreign_keys=ON;
         PRAGMA busy_timeout=5000;
         PRAGMA synchronous=NORMAL;",
    )
}

fn schema_error(message: impl Into<String>) -> rusqlite::Error {
    rusqlite::Error::SqliteFailure(
        rusqlite::ffi::Error::new(rusqlite::ffi::SQLITE_SCHEMA),
        Some(message.into()),
    )
}

fn validate_schema(connection: &Connection, allow_bootstrap: bool) -> rusqlite::Result<i64> {
    let mut statement =
        connection.prepare("SELECT name,type,sql FROM main.sqlite_schema WHERE sql IS NOT NULL")?;
    let objects: HashMap<String, (String, String)> = statement
        .query_map([], |row| Ok((row.get(0)?, (row.get(1)?, row.get(2)?))))?
        .collect::<rusqlite::Result<_>>()?;
    if objects.is_empty() && allow_bootstrap {
        return Ok(0);
    }
    if !objects
        .get("schema_migrations")
        .is_some_and(|(kind, _)| kind == "table")
    {
        return Err(schema_error(
            "Missing schema_migrations table; not a supported SFX Desk database",
        ));
    }
    let mut statement = connection.prepare(
        "SELECT version,applied_at FROM main.schema_migrations ORDER BY version LIMIT ?1",
    )?;
    let versions = statement
        .query_map([SCHEMA_HEAD + 1], |row| {
            Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (position, (version, applied_at)) in versions.iter().enumerate() {
        if *version > SCHEMA_HEAD {
            return Err(schema_error(format!(
                "Unsupported future database schema {version}; supported head is {SCHEMA_HEAD}"
            )));
        }
        if *version != position as i64 + 1 || applied_at.trim().is_empty() {
            return Err(schema_error("Malformed database migration history"));
        }
    }
    let version = versions.len() as i64;
    if version == 0 || (!allow_bootstrap && version != SCHEMA_HEAD) {
        return Err(schema_error(format!(
            "Database schema {version} requires explicit startup migration to {SCHEMA_HEAD}"
        )));
    }
    for (first_version, script) in [(1, INITIAL_MIGRATION), (2, DESKTOP_MIGRATIONS)] {
        for (offset, migration) in script
            .split("INSERT OR IGNORE INTO schema_migrations")
            .enumerate()
        {
            let object_version = first_version + offset as i64;
            for declaration in migration.split("CREATE ").skip(1) {
                let (prefix, body) = declaration
                    .split_once(" IF NOT EXISTS ")
                    .expect("bundled schema declaration");
                let kind = match prefix {
                    "TABLE" | "VIRTUAL TABLE" => "table",
                    "INDEX" | "UNIQUE INDEX" => "index",
                    "TRIGGER" => "trigger",
                    _ => return Err(schema_error("Unsupported bundled schema declaration")),
                };
                let name = body
                    .split(|character: char| character.is_whitespace() || character == '(')
                    .next()
                    .unwrap();
                let Some((actual_kind, actual_sql)) = objects.get(name) else {
                    if object_version > version {
                        continue;
                    }
                    return Err(schema_error(format!(
                        "Incomplete database schema: missing {kind} {name}"
                    )));
                };
                let terminator = if kind == "trigger" { "END;" } else { ";" };
                let end = body.find(terminator).expect("bundled schema terminator")
                    + terminator.len()
                    - 1;
                let expected_tokens = std::iter::once("CREATE")
                    .chain(prefix.split_whitespace())
                    .chain(body[..end].split_whitespace());
                if actual_kind != kind || !actual_sql.split_whitespace().eq(expected_tokens) {
                    return Err(schema_error(format!(
                        "Malformed database schema: incompatible {kind} {name}"
                    )));
                }
            }
        }
    }
    for (fts_version, prefix) in [(1, "audio_files_fts"), (2, "detail_fts")] {
        if fts_version > version {
            continue;
        }
        for (suffix, definition) in [
            ("data", "(id INTEGER PRIMARY KEY, block BLOB)"),
            (
                "idx",
                "(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID",
            ),
            ("docsize", "(id INTEGER PRIMARY KEY, sz BLOB)"),
            ("config", "(k PRIMARY KEY, v) WITHOUT ROWID"),
            ("content", "(id INTEGER PRIMARY KEY, c0, c1, c2, c3, c4)"),
        ] {
            if prefix == "audio_files_fts" && suffix == "content" {
                continue;
            }
            let name = format!("{prefix}_{suffix}");
            let expected_sql = format!("CREATE TABLE '{name}'{definition}");
            if !objects.get(&name).is_some_and(|(kind, sql)| {
                kind == "table" && sql.split_whitespace().eq(expected_sql.split_whitespace())
            }) {
                return Err(schema_error(format!(
                    "Incomplete or malformed FTS backing table {name}"
                )));
            }
        }
    }
    if version >= 5 {
        let valid_revisions: bool = connection.query_row(
            "SELECT typeof(files_revision)='blob' AND length(files_revision)=16
                 AND typeof(vectors_revision)='blob' AND length(vectors_revision)=16
             FROM main.catalog_count_revisions WHERE id=1",
            [],
            |row| row.get(0),
        )?;
        if !valid_revisions {
            return Err(schema_error("Malformed catalog count revisions"));
        }
    }
    if version >= 6 {
        let valid_identity: bool = connection.query_row(
            "SELECT typeof(revision)='blob' AND length(revision)=16
                 AND NOT EXISTS(SELECT 1 FROM main.catalog_identity_revisions WHERE id<>1)
             FROM main.catalog_identity_revisions WHERE id=1",
            [],
            |row| row.get(0),
        )?;
        if !valid_identity {
            return Err(schema_error("Malformed catalog identity revision"));
        }
    }
    if version >= 8 {
        let valid_search: bool = connection.query_row(
            "SELECT typeof(revision)='blob' AND length(revision)=16
                 AND NOT EXISTS(SELECT 1 FROM main.catalog_search_revisions WHERE id<>1)
             FROM main.catalog_search_revisions WHERE id=1",
            [],
            |row| row.get(0),
        )?;
        if !valid_search {
            return Err(schema_error("Malformed catalog search revision"));
        }
    }
    Ok(version)
}

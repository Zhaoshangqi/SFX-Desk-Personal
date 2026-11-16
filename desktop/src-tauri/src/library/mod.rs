use std::{
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

use chrono::Utc;
use rusqlite::{Connection, OptionalExtension, params};
use serde::Serialize;
use uuid::Uuid;
use walkdir::WalkDir;

const AUDIO_EXTENSIONS: &[&str] = &[
    "aac", "aif", "aiff", "bwf", "flac", "m4a", "mp3", "ogg", "opus", "wav", "wma",
];

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LibraryRecord {
    pub id: String,
    pub name: String,
    pub root_path: String,
    pub status: String,
    pub file_count: u64,
    pub failed_count: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ScanSummary {
    pub library_id: String,
    pub library_name: String,
    pub root_path: String,
    pub discovered_files: u64,
    pub indexed_files: u64,
    pub failed_files: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AudioFileRecord {
    pub id: i64,
    pub library_id: String,
    pub path: String,
    pub file_name: String,
    pub extension: String,
    pub parent_path: String,
    pub size_bytes: u64,
    pub score: Option<f64>,
}

#[derive(Debug, thiserror::Error)]
pub enum LibraryError {
    #[error("library path must be absolute: {0}")]
    RelativePath(PathBuf),
    #[error("library directory does not exist: {0}")]
    MissingDirectory(PathBuf),
    #[error("library path is not a directory: {0}")]
    NotDirectory(PathBuf),
    #[error("library path does not have a display name: {0}")]
    MissingName(PathBuf),
    #[error("database operation failed: {0}")]
    Database(#[from] rusqlite::Error),
}

pub fn scan_library(connection: &mut Connection, root: &Path) -> Result<ScanSummary, LibraryError> {
    if !root.is_absolute() {
        return Err(LibraryError::RelativePath(root.to_path_buf()));
    }
    if !root.exists() {
        return Err(LibraryError::MissingDirectory(root.to_path_buf()));
    }
    if !root.is_dir() {
        return Err(LibraryError::NotDirectory(root.to_path_buf()));
    }

    let root_path = root.to_path_buf();
    let root_text = root_path.to_string_lossy().into_owned();
    let library_name = root_path
        .file_name()
        .and_then(|name| name.to_str())
        .filter(|name| !name.trim().is_empty())
        .ok_or_else(|| LibraryError::MissingName(root_path.clone()))?
        .to_owned();
    let existing_id: Option<String> = connection
        .query_row(
            "SELECT id FROM libraries WHERE root_path = ?1",
            [&root_text],
            |row| row.get(0),
        )
        .optional()?;
    let library_id = existing_id.unwrap_or_else(|| Uuid::new_v4().to_string());
    let now = Utc::now().to_rfc3339();
    let transaction = connection.transaction()?;
    transaction.execute_batch(
        "CREATE TEMP TABLE IF NOT EXISTS scan_seen(path TEXT PRIMARY KEY); DELETE FROM scan_seen;",
    )?;

    transaction.execute(
        "INSERT INTO libraries(id, name, root_path, status, created_at, updated_at)
         VALUES (?1, ?2, ?3, 'scanning', ?4, ?4)
         ON CONFLICT(root_path) DO UPDATE SET
           name = excluded.name,
           status = 'scanning',
           updated_at = excluded.updated_at",
        params![library_id, library_name, root_text, now],
    )?;
    transaction.execute(
        "DELETE FROM scan_failures WHERE library_id = ?1",
        [&library_id],
    )?;

    let mut discovered_files = 0_u64;
    let mut indexed_files = 0_u64;
    let mut failed_files = 0_u64;
    let mut insert_file = transaction.prepare_cached(
        "INSERT INTO audio_files(
           library_id, path, file_name, stem, extension, parent_path,
           size_bytes, modified_ns, available, created_at
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, 1, ?9)
         ON CONFLICT(path) DO UPDATE SET file_name=excluded.file_name,
         stem=excluded.stem, extension=excluded.extension, parent_path=excluded.parent_path,
         size_bytes=excluded.size_bytes, modified_ns=excluded.modified_ns, available=1",
    )?;
    let mut insert_failure = transaction.prepare_cached(
        "INSERT INTO scan_failures(library_id, path, error_code, error_message, created_at)
         VALUES (?1, ?2, ?3, ?4, ?5)",
    )?;

    for entry in WalkDir::new(&root_path).follow_links(false) {
        let entry = match entry {
            Ok(entry) => entry,
            Err(error) => {
                failed_files += 1;
                let path = error
                    .path()
                    .map(|path| path.to_string_lossy().into_owned())
                    .unwrap_or_else(|| root_text.clone());
                insert_failure.execute(params![
                    library_id,
                    path,
                    "walk_error",
                    error.to_string(),
                    now
                ])?;
                continue;
            }
        };
        if !entry.file_type().is_file() || !is_supported_audio(entry.path()) {
            continue;
        }
        discovered_files += 1;
        let path = entry.path();
        transaction.execute(
            "INSERT OR IGNORE INTO scan_seen(path) VALUES(?1)",
            [path.to_string_lossy().as_ref()],
        )?;
        let metadata = match entry.metadata() {
            Ok(metadata) => metadata,
            Err(error) => {
                failed_files += 1;
                insert_failure.execute(params![
                    library_id,
                    path.to_string_lossy(),
                    "metadata_error",
                    error.to_string(),
                    now
                ])?;
                continue;
            }
        };
        let file_name = entry.file_name().to_string_lossy().into_owned();
        let stem = path
            .file_stem()
            .map(|value| value.to_string_lossy().into_owned())
            .unwrap_or_else(|| file_name.clone());
        let extension = path
            .extension()
            .map(|value| value.to_string_lossy().to_ascii_lowercase())
            .unwrap_or_default();
        let parent_path = path
            .parent()
            .unwrap_or(&root_path)
            .to_string_lossy()
            .into_owned();
        let modified_ns = metadata
            .modified()
            .unwrap_or(SystemTime::UNIX_EPOCH)
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
            .min(i64::MAX as u128) as i64;

        insert_file.execute(params![
            library_id,
            path.to_string_lossy(),
            file_name,
            stem,
            extension,
            parent_path,
            metadata.len().min(i64::MAX as u64) as i64,
            modified_ns,
            now
        ])?;
        indexed_files += 1;
    }

    drop(insert_file);
    drop(insert_failure);
    if failed_files == 0 && root_path.is_dir() {
        transaction.execute("UPDATE audio_files SET available=0 WHERE library_id=?1 AND path NOT IN (SELECT path FROM scan_seen)", [&library_id])?;
    }
    transaction.execute(
        "UPDATE libraries
         SET status = 'ready', file_count = ?2, failed_count = ?3, updated_at = ?4
         WHERE id = ?1",
        params![library_id, indexed_files as i64, failed_files as i64, now],
    )?;
    transaction.commit()?;

    Ok(ScanSummary {
        library_id,
        library_name,
        root_path: root_text,
        discovered_files,
        indexed_files,
        failed_files,
    })
}

pub fn list_libraries(connection: &Connection) -> Result<Vec<LibraryRecord>, LibraryError> {
    let mut statement = connection.prepare(
        "SELECT id, name, root_path, status, file_count, failed_count
         FROM libraries ORDER BY name COLLATE NOCASE",
    )?;
    let rows = statement.query_map([], |row| {
        Ok(LibraryRecord {
            id: row.get(0)?,
            name: row.get(1)?,
            root_path: row.get(2)?,
            status: row.get(3)?,
            file_count: row.get::<_, i64>(4)?.max(0) as u64,
            failed_count: row.get::<_, i64>(5)?.max(0) as u64,
        })
    })?;
    rows.collect::<Result<Vec<_>, _>>().map_err(Into::into)
}

pub fn search_audio_files(
    connection: &Connection,
    query: &str,
    limit: usize,
) -> Result<Vec<AudioFileRecord>, LibraryError> {
    let bounded_limit = limit.clamp(1, 500) as i64;
    let trimmed_query = query.trim();
    if trimmed_query.is_empty() {
        let mut statement = connection.prepare(
            "SELECT id, library_id, path, file_name, extension, parent_path, size_bytes
             FROM audio_files WHERE available = 1
             ORDER BY file_name COLLATE NOCASE LIMIT ?1",
        )?;
        let rows = statement.query_map([bounded_limit], map_audio_row_without_score)?;
        return rows.collect::<Result<Vec<_>, _>>().map_err(Into::into);
    }

    let Some(fts_query) = build_fts_query(trimmed_query) else {
        return Ok(Vec::new());
    };
    let mut statement = connection.prepare(
        "SELECT a.id, a.library_id, a.path, a.file_name, a.extension, a.parent_path,
                a.size_bytes, bm25(audio_files_fts) AS relevance
         FROM audio_files_fts
         JOIN audio_files a ON a.id = audio_files_fts.rowid
         WHERE audio_files_fts MATCH ?1 AND a.available = 1
         ORDER BY relevance, a.file_name COLLATE NOCASE
         LIMIT ?2",
    )?;
    let rows = statement.query_map(params![fts_query, bounded_limit], |row| {
        Ok(AudioFileRecord {
            id: row.get(0)?,
            library_id: row.get(1)?,
            path: row.get(2)?,
            file_name: row.get(3)?,
            extension: row.get(4)?,
            parent_path: row.get(5)?,
            size_bytes: row.get::<_, i64>(6)?.max(0) as u64,
            score: Some(-row.get::<_, f64>(7)?),
        })
    })?;
    rows.collect::<Result<Vec<_>, _>>().map_err(Into::into)
}

fn map_audio_row_without_score(row: &rusqlite::Row<'_>) -> rusqlite::Result<AudioFileRecord> {
    Ok(AudioFileRecord {
        id: row.get(0)?,
        library_id: row.get(1)?,
        path: row.get(2)?,
        file_name: row.get(3)?,
        extension: row.get(4)?,
        parent_path: row.get(5)?,
        size_bytes: row.get::<_, i64>(6)?.max(0) as u64,
        score: None,
    })
}

fn build_fts_query(query: &str) -> Option<String> {
    let terms: Vec<String> = query
        .split_whitespace()
        .map(|term| term.trim_matches(|character: char| character.is_ascii_punctuation()))
        .filter(|term| !term.is_empty())
        .take(16)
        .map(|term| format!("\"{}\"*", term.replace('"', "\"\"")))
        .collect();
    (!terms.is_empty()).then(|| terms.join(" AND "))
}

fn is_supported_audio(path: &Path) -> bool {
    path.extension()
        .and_then(|extension| extension.to_str())
        .map(|extension| {
            AUDIO_EXTENSIONS
                .iter()
                .any(|supported| extension.eq_ignore_ascii_case(supported))
        })
        .unwrap_or(false)
}

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS libraries (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'ready',
    file_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audio_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    path TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    stem TEXT NOT NULL,
    extension TEXT NOT NULL,
    parent_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    modified_ns INTEGER NOT NULL,
    available INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audio_files_library ON audio_files(library_id);
CREATE INDEX IF NOT EXISTS idx_audio_files_name ON audio_files(file_name COLLATE NOCASE);

CREATE VIRTUAL TABLE IF NOT EXISTS audio_files_fts USING fts5(
    file_name,
    stem,
    path,
    content='audio_files',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS audio_files_after_insert AFTER INSERT ON audio_files BEGIN
    INSERT INTO audio_files_fts(rowid, file_name, stem, path)
    VALUES (new.id, new.file_name, new.stem, new.path);
END;

CREATE TRIGGER IF NOT EXISTS audio_files_after_delete AFTER DELETE ON audio_files BEGIN
    INSERT INTO audio_files_fts(audio_files_fts, rowid, file_name, stem, path)
    VALUES ('delete', old.id, old.file_name, old.stem, old.path);
END;

CREATE TRIGGER IF NOT EXISTS audio_files_after_update AFTER UPDATE ON audio_files BEGIN
    INSERT INTO audio_files_fts(audio_files_fts, rowid, file_name, stem, path)
    VALUES ('delete', old.id, old.file_name, old.stem, old.path);
    INSERT INTO audio_files_fts(rowid, file_name, stem, path)
    VALUES (new.id, new.file_name, new.stem, new.path);
END;

CREATE TABLE IF NOT EXISTS ingest_tasks (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    state TEXT NOT NULL,
    discovered_count INTEGER NOT NULL DEFAULT 0,
    completed_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES ingest_tasks(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    state TEXT NOT NULL,
    error_code TEXT,
    UNIQUE(task_id, path)
);

CREATE TABLE IF NOT EXISTS vector_generations (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    embedding_space_id TEXT NOT NULL,
    dimension INTEGER NOT NULL,
    state TEXT NOT NULL,
    row_count INTEGER NOT NULL DEFAULT 0,
    matrix_path TEXT,
    ids_path TEXT,
    created_at TEXT NOT NULL,
    activated_at TEXT
);

CREATE TABLE IF NOT EXISTS component_state (
    audio_file_id INTEGER NOT NULL REFERENCES audio_files(id) ON DELETE CASCADE,
    component TEXT NOT NULL,
    state TEXT NOT NULL,
    version TEXT NOT NULL,
    claim_generation TEXT,
    claimed_at TEXT,
    lease_deadline TEXT,
    last_error_code TEXT,
    PRIMARY KEY(audio_file_id, component)
);

CREATE TABLE IF NOT EXISTS scan_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id TEXT REFERENCES libraries(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    error_code TEXT NOT NULL,
    error_message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS preview_cache (
    cache_key TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    proxy_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS export_jobs (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    destination_root TEXT NOT NULL,
    file_count INTEGER NOT NULL,
    error_code TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

INSERT OR IGNORE INTO schema_migrations(version, applied_at)
VALUES (1, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

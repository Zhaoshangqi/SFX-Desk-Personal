CREATE TABLE IF NOT EXISTS audio_details (
    file_id INTEGER PRIMARY KEY REFERENCES audio_files(id) ON DELETE CASCADE,
    source_id TEXT,
    duration_ms INTEGER,
    sample_rate INTEGER,
    channels INTEGER,
    description TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT '',
    vendor TEXT NOT NULL DEFAULT '',
    collection TEXT NOT NULL DEFAULT '',
    ucs_catid TEXT NOT NULL DEFAULT '',
    ucs_category TEXT NOT NULL DEFAULT '',
    ucs_subcategory TEXT NOT NULL DEFAULT '',
    ucs_confidence REAL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_details_ucs ON audio_details(ucs_catid);
CREATE VIRTUAL TABLE IF NOT EXISTS detail_fts USING fts5(
    file_name, description, keywords, category, path, tokenize='unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS vector_rows (
    generation_id TEXT NOT NULL REFERENCES vector_generations(id),
    row_index INTEGER NOT NULL,
    file_id INTEGER NOT NULL REFERENCES audio_files(id) ON DELETE CASCADE,
    PRIMARY KEY(generation_id,row_index),
    UNIQUE(generation_id,file_id)
);
CREATE INDEX IF NOT EXISTS idx_vector_rows_file ON vector_rows(file_id);
CREATE TABLE IF NOT EXISTS favorites (
    file_id INTEGER PRIMARY KEY REFERENCES audio_files(id) ON DELETE CASCADE,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS file_tags (
    file_id INTEGER NOT NULL REFERENCES audio_files(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY(file_id,tag)
);
CREATE TABLE IF NOT EXISTS ai_jobs (
    id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL REFERENCES libraries(id),
    state TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    current_path TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS path_aliases (
    library_id TEXT NOT NULL REFERENCES libraries(id),
    original_root TEXT NOT NULL,
    replacement_root TEXT NOT NULL,
    PRIMARY KEY(library_id,original_root)
);
CREATE TABLE IF NOT EXISTS search_history (
    query TEXT NOT NULL,
    mode TEXT NOT NULL,
    used_at TEXT NOT NULL,
    PRIMARY KEY(query,mode)
);
CREATE TABLE IF NOT EXISTS saved_searches (
    name TEXT PRIMARY KEY,
    options_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS detail_cleanup AFTER DELETE ON audio_files BEGIN
    DELETE FROM detail_fts WHERE rowid=old.id;
END;
CREATE TRIGGER IF NOT EXISTS invalidate_changed_audio AFTER UPDATE OF size_bytes, modified_ns ON audio_files
WHEN old.size_bytes != new.size_bytes OR (old.modified_ns != 0 AND old.modified_ns != new.modified_ns)
BEGIN
    DELETE FROM vector_rows WHERE file_id=new.id;
    DELETE FROM component_state WHERE audio_file_id=new.id;
END;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(2,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS collections (
    id TEXT PRIMARY KEY,
    parent_id TEXT REFERENCES collections(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL CHECK(kind IN ('folder','playlist')),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_collection_name ON collections(ifnull(parent_id,''),name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_collection_parent ON collections(parent_id,position);
CREATE TABLE IF NOT EXISTS playlist_items (
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES audio_files(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY(collection_id,file_id)
);
CREATE INDEX IF NOT EXISTS idx_playlist_position ON playlist_items(collection_id,position);
CREATE INDEX IF NOT EXISTS idx_playlist_file ON playlist_items(file_id);
CREATE TABLE IF NOT EXISTS library_favorites (
    library_id TEXT PRIMARY KEY REFERENCES libraries(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS interaction_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id INTEGER NOT NULL REFERENCES audio_files(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    used_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_search_history (
    signature TEXT PRIMARY KEY,
    options_json TEXT NOT NULL,
    used_at TEXT NOT NULL
);
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(3,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE INDEX IF NOT EXISTS idx_audio_files_available ON audio_files(available);
CREATE TABLE IF NOT EXISTS vector_mapping_revisions (
    generation_id TEXT PRIMARY KEY REFERENCES vector_generations(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS vector_mapping_insert AFTER INSERT ON vector_rows BEGIN
    INSERT INTO vector_mapping_revisions(generation_id,revision) VALUES(new.generation_id,1)
    ON CONFLICT(generation_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER IF NOT EXISTS vector_mapping_delete AFTER DELETE ON vector_rows
WHEN EXISTS(SELECT 1 FROM vector_generations WHERE id=old.generation_id)
BEGIN
    INSERT INTO vector_mapping_revisions(generation_id,revision) VALUES(old.generation_id,1)
    ON CONFLICT(generation_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER IF NOT EXISTS vector_mapping_update AFTER UPDATE ON vector_rows BEGIN
    INSERT INTO vector_mapping_revisions(generation_id,revision) VALUES(old.generation_id,1)
    ON CONFLICT(generation_id) DO UPDATE SET revision=revision+1;
    INSERT INTO vector_mapping_revisions(generation_id,revision) VALUES(new.generation_id,1)
    ON CONFLICT(generation_id) DO UPDATE SET revision=revision+1;
END;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(4,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS catalog_count_revisions (
    id INTEGER PRIMARY KEY CHECK(id=1),
    files_revision BLOB NOT NULL DEFAULT (randomblob(16)),
    vectors_revision BLOB NOT NULL DEFAULT (randomblob(16))
);
INSERT OR IGNORE INTO catalog_count_revisions(id) VALUES(1);
CREATE TRIGGER IF NOT EXISTS catalog_count_file_insert AFTER INSERT ON audio_files BEGIN
    UPDATE catalog_count_revisions SET files_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_file_delete AFTER DELETE ON audio_files BEGIN
    UPDATE catalog_count_revisions SET files_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_vector_insert AFTER INSERT ON vector_rows
WHEN EXISTS(SELECT 1 FROM vector_generations WHERE id=new.generation_id AND state='active')
BEGIN
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_vector_delete AFTER DELETE ON vector_rows
WHEN EXISTS(SELECT 1 FROM vector_generations WHERE id=old.generation_id AND state='active')
BEGIN
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_vector_update AFTER UPDATE OF generation_id,file_id ON vector_rows
WHEN (old.generation_id IS NOT new.generation_id OR old.file_id IS NOT new.file_id)
AND EXISTS(SELECT 1 FROM vector_generations
           WHERE id IN (old.generation_id,new.generation_id) AND state='active')
BEGIN
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_generation_insert AFTER INSERT ON vector_generations
WHEN new.state='active' OR EXISTS(SELECT 1 FROM vector_rows WHERE generation_id=new.id)
BEGIN
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_generation_update AFTER UPDATE OF id,state ON vector_generations
WHEN (old.state='active') != (new.state='active')
OR (old.id IS NOT new.id AND (old.state='active' OR new.state='active'))
BEGIN
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_count_generation_delete BEFORE DELETE ON vector_generations BEGIN
    DELETE FROM vector_rows WHERE generation_id=old.id;
    UPDATE catalog_count_revisions SET vectors_revision=randomblob(16) WHERE id=1 AND old.state='active';
END;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(5,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS catalog_identity_revisions (
    id INTEGER PRIMARY KEY CHECK(id=1),
    revision BLOB NOT NULL DEFAULT (randomblob(16))
);
INSERT OR IGNORE INTO catalog_identity_revisions(id) VALUES(1);
CREATE TRIGGER IF NOT EXISTS catalog_identity_insert AFTER INSERT ON audio_files BEGIN
    UPDATE catalog_identity_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_identity_delete AFTER DELETE ON audio_files BEGIN
    UPDATE catalog_identity_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_identity_update AFTER UPDATE ON audio_files
WHEN old.id IS NOT new.id OR old.library_id IS NOT new.library_id OR old.path IS NOT new.path
OR old.size_bytes IS NOT new.size_bytes OR old.modified_ns IS NOT new.modified_ns
BEGIN
    UPDATE catalog_identity_revisions SET revision=randomblob(16) WHERE id=1;
END;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS catalog_keyword_revisions (
    file_id INTEGER PRIMARY KEY REFERENCES audio_files(id) ON DELETE CASCADE ON UPDATE CASCADE,
    revision BLOB NOT NULL DEFAULT (randomblob(16)) CHECK(typeof(revision)='blob' AND length(revision)=16)
);
CREATE TRIGGER IF NOT EXISTS catalog_keyword_file_insert AFTER INSERT ON audio_files BEGIN
    INSERT INTO catalog_keyword_revisions(file_id,revision) VALUES(new.id,randomblob(16))
    ON CONFLICT(file_id) DO UPDATE SET revision=excluded.revision;
END;
CREATE TRIGGER IF NOT EXISTS catalog_keyword_file_delete AFTER DELETE ON audio_files BEGIN
    DELETE FROM catalog_keyword_revisions WHERE file_id=old.id;
END;
CREATE TRIGGER IF NOT EXISTS catalog_keyword_file_update AFTER UPDATE ON audio_files
WHEN old.id IS NOT new.id OR old.file_name IS NOT new.file_name
BEGIN
    DELETE FROM catalog_keyword_revisions WHERE file_id=old.id AND old.id IS NOT new.id;
    INSERT INTO catalog_keyword_revisions(file_id,revision) VALUES(new.id,randomblob(16))
    ON CONFLICT(file_id) DO UPDATE SET revision=excluded.revision;
END;
CREATE TRIGGER IF NOT EXISTS catalog_keyword_details_insert AFTER INSERT ON audio_details BEGIN
    INSERT INTO catalog_keyword_revisions(file_id,revision)
    SELECT id,randomblob(16) FROM audio_files WHERE id=new.file_id
    ON CONFLICT(file_id) DO UPDATE SET revision=excluded.revision;
END;
CREATE TRIGGER IF NOT EXISTS catalog_keyword_details_delete AFTER DELETE ON audio_details BEGIN
    INSERT INTO catalog_keyword_revisions(file_id,revision)
    SELECT id,randomblob(16) FROM audio_files WHERE id=old.file_id
    ON CONFLICT(file_id) DO UPDATE SET revision=excluded.revision;
END;
CREATE TRIGGER IF NOT EXISTS catalog_keyword_details_update AFTER UPDATE ON audio_details
WHEN old.file_id IS NOT new.file_id OR old.metadata_json IS NOT new.metadata_json
OR old.description IS NOT new.description OR old.keywords IS NOT new.keywords
OR old.ucs_category IS NOT new.ucs_category OR old.ucs_subcategory IS NOT new.ucs_subcategory
BEGIN
    INSERT INTO catalog_keyword_revisions(file_id,revision)
    SELECT id,randomblob(16) FROM audio_files WHERE id IN (old.file_id,new.file_id)
    ON CONFLICT(file_id) DO UPDATE SET revision=excluded.revision;
END;
INSERT OR IGNORE INTO catalog_keyword_revisions(file_id) SELECT id FROM audio_files;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(7,strftime('%Y-%m-%dT%H:%M:%fZ','now'));
CREATE TABLE IF NOT EXISTS catalog_search_revisions (
    id INTEGER PRIMARY KEY CHECK(id=1),
    revision BLOB NOT NULL DEFAULT (randomblob(16)) CHECK(typeof(revision)='blob' AND length(revision)=16)
);
INSERT OR IGNORE INTO catalog_search_revisions(id) VALUES(1);
CREATE TRIGGER IF NOT EXISTS catalog_search_file_insert AFTER INSERT ON audio_files BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_file_delete AFTER DELETE ON audio_files BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_file_update AFTER UPDATE ON audio_files BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_details_insert AFTER INSERT ON audio_details BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_details_delete AFTER DELETE ON audio_details BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_details_update AFTER UPDATE ON audio_details BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_keyword_insert AFTER INSERT ON catalog_keyword_revisions BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_keyword_delete AFTER DELETE ON catalog_keyword_revisions BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS catalog_search_keyword_update AFTER UPDATE ON catalog_keyword_revisions BEGIN
    UPDATE catalog_search_revisions SET revision=randomblob(16) WHERE id=1;
END;
INSERT OR IGNORE INTO schema_migrations(version,applied_at)
VALUES(8,strftime('%Y-%m-%dT%H:%M:%fZ','now'));

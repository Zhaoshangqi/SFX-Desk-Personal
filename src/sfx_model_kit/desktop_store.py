from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

import numpy as np

SPACE = "clap-lora-v3"
ENCODER = "clap-audio-v2-b1fix"
DIMENSION = 512


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def connect(database: Path):
    connection = sqlite3.connect(database, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(database: Path) -> None:
    schema = Path(__file__).with_name("desktop_schema.sql").read_text()
    migrations = [(1, Path(__file__).with_name("desktop_initial_schema.sql").read_text())]
    start = 0
    for version in range(2, 9):
        marker = f"VALUES({version},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
        end = schema.index(marker) + len(marker)
        migrations.append((version, schema[start:end]))
        start = end
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as reader:
        reader.execute("BEGIN")
        version = _validate_initialization_schema(reader, migrations)
        reader.rollback()
        if version == 8:
            return
        with connect(database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            version = _validate_initialization_schema(connection, migrations)
            for migration_version, script in migrations:
                if migration_version <= version:
                    continue
                statement = ""
                for line in script.splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        connection.execute(statement)
                        statement = ""
                if statement.strip():
                    raise ValueError("Incomplete bundled migration")
            if version < 7:
                complete = connection.execute(
                    "SELECT NOT EXISTS(SELECT 1 FROM audio_files AS files "
                    "LEFT JOIN catalog_keyword_revisions AS revisions ON revisions.file_id=files.id "
                    "WHERE revisions.file_id IS NULL OR typeof(revisions.revision)<>'blob' "
                    "OR length(revisions.revision)<>16) AND NOT EXISTS("
                    "SELECT 1 FROM catalog_keyword_revisions AS revisions "
                    "LEFT JOIN audio_files AS files ON files.id=revisions.file_id WHERE files.id IS NULL)"
                ).fetchone()[0]
                if not complete:
                    raise ValueError("Incomplete keyword revision backfill")
            _validate_initialization_schema(connection, migrations)


def _validate_initialization_schema(connection, migrations) -> int:
    objects = {name: (kind, sql) for name, kind, sql in connection.execute(
        "SELECT name,type,sql FROM main.sqlite_schema WHERE sql IS NOT NULL"
    )}
    history = objects.get("schema_migrations")
    if history is None or history[0] != "table":
        raise ValueError("Missing or malformed schema_migrations; native initialization required")
    versions = connection.execute(
        "SELECT version,applied_at FROM main.schema_migrations ORDER BY version LIMIT 9"
    ).fetchall()
    for position, (version, applied_at) in enumerate(versions, 1):
        if type(version) is not int or version != position or not isinstance(applied_at, str) or not applied_at.strip():
            raise ValueError("Malformed database migration history")
        if version > 8:
            raise ValueError("Unsupported future database schema")
    version = len(versions)
    if not version:
        raise ValueError("Missing database migration history")
    for migration_version, script in migrations:
        for declaration in script.split("CREATE ")[1:]:
            prefix, body = declaration.split(" IF NOT EXISTS ", 1)
            kind = {"TABLE": "table", "VIRTUAL TABLE": "table", "INDEX": "index",
                    "UNIQUE INDEX": "index", "TRIGGER": "trigger"}[prefix]
            name = re.split(r"[\s(]", body, maxsplit=1)[0]
            actual = objects.get(name)
            if actual is None and migration_version > version:
                continue
            terminator = "END;" if kind == "trigger" else ";"
            end = body.index(terminator) + len(terminator) - 1
            expected = f"CREATE {prefix} {body[:end]}"
            if actual is None or actual[0] != kind or actual[1].split() != expected.split():
                raise ValueError(f"Incomplete or malformed database schema: {name}")
    for fts_version, prefix in ((1, "audio_files_fts"), (2, "detail_fts")):
        if fts_version > version:
            continue
        for suffix, definition in (
            ("data", "(id INTEGER PRIMARY KEY, block BLOB)"),
            ("idx", "(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID"),
            ("docsize", "(id INTEGER PRIMARY KEY, sz BLOB)"),
            ("config", "(k PRIMARY KEY, v) WITHOUT ROWID"),
            ("content", "(id INTEGER PRIMARY KEY, c0, c1, c2, c3, c4)"),
        ):
            if prefix == "audio_files_fts" and suffix == "content":
                continue
            name = f"{prefix}_{suffix}"
            expected = f"CREATE TABLE '{name}'{definition}"
            actual = objects.get(name)
            if actual is None or actual[0] != "table" or actual[1].split() != expected.split():
                raise ValueError(f"Incomplete or malformed FTS backing table {name}")
    if version >= 5:
        revisions = connection.execute(
            "SELECT files_revision,vectors_revision FROM main.catalog_count_revisions WHERE id=1"
        ).fetchall()
        if len(revisions) != 1 or any(type(value) is not bytes or len(value) != 16 for value in revisions[0]):
            raise ValueError("Malformed catalog count revisions")
    if version >= 6:
        revisions = connection.execute("SELECT id,revision FROM main.catalog_identity_revisions LIMIT 2").fetchall()
        if len(revisions) != 1 or revisions[0][0] != 1 or type(revisions[0][1]) is not bytes or len(revisions[0][1]) != 16:
            raise ValueError("Malformed catalog identity revision")
    if version >= 8:
        revisions = connection.execute("SELECT id,revision FROM main.catalog_search_revisions LIMIT 2").fetchall()
        if len(revisions) != 1 or revisions[0][0] != 1 or type(revisions[0][1]) is not bytes or len(revisions[0][1]) != 16:
            raise ValueError("Malformed catalog search revision")
    return version


def put_details(connection, file_id: int, values: dict) -> None:
    fields = ("source_id", "duration_ms", "sample_rate", "channels", "description", "keywords",
              "vendor", "collection", "ucs_catid", "ucs_category", "ucs_subcategory",
              "ucs_confidence", "metadata_json")
    defaults = {key: "" for key in fields[4:11]}
    defaults.update(metadata_json="{}")
    params = [values.get(key, defaults.get(key)) for key in fields]
    connection.execute(
        f"INSERT INTO audio_details(file_id,{','.join(fields)}) VALUES ({','.join(['?'] * 14)}) "
        "ON CONFLICT(file_id) DO UPDATE SET " + ",".join(f"{key}=excluded.{key}" for key in fields),
        [file_id, *params],
    )
    file = connection.execute("SELECT file_name,path FROM audio_files WHERE id=?", (file_id,)).fetchone()
    connection.execute("DELETE FROM detail_fts WHERE rowid=?", (file_id,))
    category = " ".join(str(values.get(key) or "") for key in ("ucs_catid", "ucs_category", "ucs_subcategory", "collection", "vendor"))
    connection.execute("INSERT INTO detail_fts(rowid,file_name,description,keywords,category,path) VALUES(?,?,?,?,?,?)",
                       (file_id, file["file_name"], values.get("description", ""), values.get("keywords", ""), category, file["path"]))


def verify_models(model_root: Path, source_models: Path | None = None) -> dict:
    manifest = json.loads((model_root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("embedding_space_id") != SPACE:
        raise ValueError("Model manifest has incompatible embedding space")
    verified = {}
    for entry in manifest["files"]:
        relative = entry["relative_path"]
        target = (model_root / relative).resolve()
        if not target.is_relative_to(model_root.resolve()):
            raise ValueError("Model manifest path escapes its root")
        checksum = digest(target)
        if checksum != entry["sha256"]:
            raise ValueError(f"Model hash mismatch: {relative}")
        verified[relative] = checksum
        if source_models and relative in (
            "onnx/quantized/clap_audio_encoder_f32.onnx",
            "onnx/quantized/clap_text_encoder_f16.onnx",
            "onnx/quantized/ucs_classifier_f32.onnx",
        ) and digest(source_models / relative) != checksum:
            raise ValueError(f"Source and personal models differ: {relative}")
    return verified


def fingerprint(root: Path) -> dict:
    result = {}
    for name in ("meta.json", "ids.txt", "vectors.bin", "soundseeker.db", "soundseeker.db-wal"):
        path = root / name
        if path.exists():
            stat = path.stat()
            result[name] = [stat.st_size, stat.st_mtime_ns]
    if result.get("soundseeker.db-wal", [0])[0]:
        raise ValueError("SoundSeeker database has pending writes; wait for a stable checkpoint")
    return result


def validate_matrix(path: Path, rows: int) -> None:
    if rows <= 0 or path.stat().st_size != rows * DIMENSION * 4:
        raise ValueError("Vector file size does not match searchable_count")
    matrix = np.memmap(path, dtype="<f4", mode="r", shape=(rows, DIMENSION))
    try:
        for start in range(0, rows, 4096):
            batch = np.array(matrix[start:start + 4096], copy=True)
            norms = np.linalg.norm(batch, axis=1)
            if not np.isfinite(batch).all() or not np.all((norms > 0.98) & (norms < 1.02)):
                raise ValueError("Invalid or non-normalized CLAP vectors")
    finally:
        del matrix


def _managed_generation_file(path: Path):
    file_info = None
    for ancestor in (path, *path.parents):
        info = ancestor.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Reparse target is not an owned generation file: {ancestor}")
        if ancestor == path:
            file_info = info
    if not stat.S_ISREG(file_info.st_mode):
        raise ValueError(f"Expected an ordinary generation file: {path}")
    return file_info


def _relocated_generation_paths(data_root, library_id, generation_id, stored_matrix, stored_ids):
    if any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value)
           or value.endswith(".") or PureWindowsPath(value).is_reserved() for value in (library_id, generation_id)):
        return None
    if any(not isinstance(value, str) or "\x00" in value or
           any(part in (".", "..") for part in re.split(r"[\\/]", value)) for value in (stored_matrix, stored_ids)):
        return None
    tail = ("libraries", library_id, "generations", generation_id)
    old_matrix, old_ids = Path(stored_matrix), Path(stored_ids)
    if (not old_matrix.is_absolute() or not old_ids.is_absolute()
            or old_matrix.parts[-5:] != (*tail, "vectors.bin")
            or old_ids.parts[-5:] != (*tail, "local_ids.json")
            or old_matrix.parents[4] != old_ids.parents[4]):
        return None
    directory = Path(os.path.abspath(data_root)).joinpath(*tail)
    return directory / "vectors.bin", directory / "local_ids.json"


def rebase_managed_generations(database: Path, data_root: Path) -> int:
    data_root = Path(os.path.abspath(data_root))
    updates = []
    with connect(database) as connection:
        connection.execute("BEGIN")
        generations = connection.execute("SELECT * FROM vector_generations WHERE state IN ('active','retired')").fetchall()
        for generation in generations:
            library_id, generation_id = generation["library_id"], generation["id"]
            stored_matrix, stored_ids = generation["matrix_path"], generation["ids_path"]
            paths = _relocated_generation_paths(data_root, library_id, generation_id, stored_matrix, stored_ids)
            if paths is None:
                continue
            matrix, ids = paths
            directory = matrix.parent
            if Path(stored_matrix) == matrix and Path(stored_ids) == ids:
                continue
            try:
                row_count = generation["row_count"]
                if (generation["dimension"] != DIMENSION or generation["embedding_space_id"] != SPACE
                        or type(row_count) is not int or row_count <= 0):
                    raise ValueError("Incompatible generation metadata")
                if _managed_generation_file(matrix).st_size != row_count * DIMENSION * 4:
                    raise ValueError("Current-profile matrix size mismatch")
                _managed_generation_file(ids)
                local_ids = json.loads(ids.read_text(encoding="utf-8"))
                if (not isinstance(local_ids, list) or len(local_ids) != row_count
                        or any(type(value) is not int or value <= 0 for value in local_ids)
                        or len(set(local_ids)) != row_count):
                    raise ValueError("Current-profile generation IDs are invalid")
                manifest_path = directory / "manifest.json"
                _managed_generation_file(manifest_path)
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if (not isinstance(manifest, dict) or manifest.get("embeddingSpaceId") != SPACE
                        or manifest.get("dimension") != DIMENSION or manifest.get("rowCount") != row_count
                        or manifest.get("id", generation_id) != generation_id
                        or manifest.get("libraryId", library_id) != library_id):
                    raise ValueError("Current-profile generation manifest mismatch")
                rows = connection.execute(
                    "SELECT v.row_index,v.file_id,a.library_id FROM vector_rows v "
                    "LEFT JOIN audio_files a ON a.id=v.file_id WHERE v.generation_id=?", (generation_id,)
                ).fetchall()
                if any(type(row["row_index"]) is not int or not 0 <= row["row_index"] < row_count
                       or local_ids[row["row_index"]] != row["file_id"] or row["library_id"] != library_id for row in rows):
                    raise ValueError("Current-profile generation ID mapping mismatch")
            except (OSError, ValueError, TypeError) as error:
                raise ValueError(f"Cannot relocate managed vector generation {generation_id}: "
                                 f"current-profile index files are missing, corrupt, or unsafe: {error}") from error
            updates.append((str(matrix), str(ids), generation_id, stored_matrix, stored_ids))
        connection.executemany(
            "UPDATE vector_generations SET matrix_path=?,ids_path=? WHERE id=? AND matrix_path=? AND ids_path=?", updates
        )
    return len(updates)


def import_soundseeker(database: Path, data_root: Path, source: Path, model_hashes: dict) -> dict:
    from .import_reuse import reuse_completed_import
    from .import_metadata import import_metadata
    before = fingerprint(source)
    meta = json.loads((source / "meta.json").read_text(encoding="utf-8"))
    if not meta.get("vectors_complete"):
        raise ValueError("SoundSeeker is still indexing")
    if meta.get("embedding_space_id") != SPACE or meta.get("encoder_version") != ENCODER:
        raise ValueError("Incompatible SoundSeeker model or encoder")
    if not model_hashes:
        raise ValueError("Model hashes must be verified before import")
    source_ids = (source / "ids.txt").read_text(encoding="utf-8").splitlines()
    count = int(meta["searchable_count"])
    if len(source_ids) != count or len(set(source_ids)) != count or any(not value for value in source_ids):
        raise ValueError("Vector ID count, uniqueness or empty-ID validation failed")
    library_id = "ss-" + hashlib.sha256(str(source.resolve()).encode()).hexdigest()[:20]
    with connect(database) as connection:
        connection.execute("BEGIN")
        reused = reuse_completed_import(connection, data_root, library_id, source, meta, model_hashes, before)
        if reused is not None:
            return reused
    generation_id = str(uuid.uuid4())
    generation = data_root / "libraries" / library_id / "generations" / generation_id
    generation.mkdir(parents=True, exist_ok=False)
    committed = False
    try:
        checksums = {}
        for name in ("meta.json", "ids.txt", "vectors.bin", "soundseeker.db"):
            shutil.copyfile(source / name, generation / name)
            checksums[name] = digest(generation / name)
            if checksums[name] != digest(source / name):
                raise ValueError(f"Source changed while copying {name}")
        if before != fingerprint(source):
            raise ValueError("Source index changed while copying; activation refused")
        validate_matrix(generation / "vectors.bin", count)
        snapshot = sqlite3.connect((generation / "soundseeker.db").as_uri() + "?mode=ro&immutable=1", uri=True)
        snapshot.row_factory = sqlite3.Row
        try:
            if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Source database integrity check failed")
            valid_ids = {row[0] for row in snapshot.execute("SELECT id FROM audio_files WHERE vector_state=1")}
            if valid_ids != set(source_ids):
                raise ValueError("Database vector IDs do not match ordered vector file IDs")
            total = snapshot.execute("SELECT count(*) FROM audio_files").fetchone()[0]
            if total != int(meta["count"]):
                raise ValueError("Database count differs from metadata")
            source_root = meta.get("active_source_path") or meta["source_path"]
            manifest = {"id": generation_id, "embeddingSpaceId": SPACE, "encoderVersion": ENCODER,
                        "dimension": DIMENSION, "rowCount": count, "sourceFingerprint": before,
                        "sourceChecksums": checksums, "modelHashes": model_hashes, "createdAt": now()}
            (generation / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            with connect(database) as connection:
                existing = connection.execute("SELECT id FROM libraries WHERE root_path=?", (source_root,)).fetchone()
                if existing and existing[0] != library_id:
                    raise ValueError("This source root already belongs to another library")
                connection.execute("INSERT INTO libraries(id,name,root_path,status,file_count,created_at,updated_at) "
                                   "VALUES(?,?,?,'ready',?,?,?) ON CONFLICT(id) DO UPDATE SET "
                                   "file_count=excluded.file_count,status='ready',updated_at=excluded.updated_at",
                                   (library_id, meta["display_name"], source_root, total, now(), now()))
                id_map = import_metadata(connection, snapshot, library_id)
                local_ids = [id_map[source_id] for source_id in source_ids]
                (generation / "local_ids.json").write_text(json.dumps(local_ids), encoding="utf-8")
                connection.execute("UPDATE vector_generations SET state='retired' WHERE library_id=? AND state='active'", (library_id,))
                connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at,activated_at) "
                                   "VALUES(?,?,?,512,'active',?,?,?,?,?)",
                                   (generation_id, library_id, SPACE, count, str(generation / "vectors.bin"), str(generation / "local_ids.json"), now(), now()))
                connection.executemany("INSERT INTO vector_rows(generation_id,row_index,file_id) VALUES(?,?,?)",
                                       ((generation_id, row_index, file_id) for row_index, file_id in enumerate(local_ids)))
                if meta.get("source_path") and meta["source_path"] != source_root:
                    connection.execute("INSERT OR REPLACE INTO path_aliases VALUES(?,?,?)", (library_id, source_root, meta["source_path"]))
                if before != fingerprint(source):
                    raise ValueError("Source index changed before activation; import rolled back")
            committed = True
        finally:
            snapshot.close()
        return {"libraryId": library_id, "generationId": generation_id, "files": total,
                "vectors": count, "unsearchable": total - count, "sourceUnchanged": True, "reused": False}
    finally:
        if not committed:
            if generation.resolve().is_relative_to((data_root / "libraries").resolve()):
                shutil.rmtree(generation)

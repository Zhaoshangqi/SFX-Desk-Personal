import json
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

import numpy as np

from .desktop_store import DIMENSION, SPACE, connect, now
from .request_context import checkpoint


GENERATION_QUERY = (
    "SELECT g.*,COALESCE(r.revision,0) AS mapping_revision FROM vector_generations g "
    "LEFT JOIN vector_mapping_revisions r ON r.generation_id=g.id "
    "WHERE g.library_id=? AND g.state='active' ORDER BY g.id"
)


def fingerprint(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_dev, stat.st_ino


def write_synced(path, payload):
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def unpublished_output(database, root, directory, identifier):
    try:
        yield
    except BaseException:
        try:
            with connect(database) as connection:
                retained = connection.execute("SELECT 1 FROM vector_generations WHERE id=?", (identifier,)).fetchone()
            resolved = directory.resolve(strict=True)
            if retained is None and resolved == directory and resolved.is_relative_to(root) and resolved.name == identifier:
                for name in ("vectors.bin", "local_ids.json", "manifest.json"):
                    path = resolved / name
                    if path.exists() and not path.is_symlink() and path.resolve().parent == resolved:
                        path.unlink()
                resolved.rmdir()
        except (OSError, sqlite3.Error):
            pass
        raise


def compact_library(database, data_root, library_id, *, min_generations=64,
                    max_generations=4096, max_rows=65536, before_publish=None,
                    min_source_rows=1, max_source_rows=256, background_checkpoint=None, cancel_checkpoint=None):
    if not isinstance(library_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", library_id):
        raise ValueError("Invalid library ID")
    if not 2 <= min_generations <= max_generations <= 4096 or not 1 <= max_rows <= 65536:
        raise ValueError("Invalid compaction budget")
    if not 1 <= min_source_rows <= max_source_rows <= 65536:
        raise ValueError("Invalid compaction source tier")
    if background_checkpoint is not None:
        background_checkpoint()
    root = Path(data_root).resolve(strict=True)
    selected = []
    count = 0
    with connect(database) as connection:
        connection.execute("BEGIN")
        for row in connection.execute(GENERATION_QUERY, (library_id,)):
            checkpoint()
            generation = dict(row)
            if generation["embedding_space_id"] != SPACE or generation["dimension"] != DIMENSION:
                continue
            if not min_source_rows <= generation["row_count"] <= max_source_rows:
                continue
            if count + generation["row_count"] > max_rows or len(selected) >= max_generations:
                break
            path = Path(generation["matrix_path"]).resolve(strict=True)
            if not path.is_relative_to(root):
                raise ValueError("Compaction source is outside the managed data directory")
            signature = fingerprint(path)
            if signature[0] != generation["row_count"] * DIMENSION * 4:
                raise ValueError("Invalid source matrix size")
            rows = [tuple(item) for item in connection.execute(
                "SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index", (generation["id"],))]
            if any(position < 0 or position >= generation["row_count"] for position, file_id in rows):
                raise ValueError("Invalid source row mapping")
            selected.append((generation, path, signature, rows))
            count += generation["row_count"]
    if len(selected) < min_generations:
        return {"state": "not_needed", "sourceGenerations": len(selected)}
    file_ids = [file_id for generation, path, signature, rows in selected for position, file_id in rows]
    if len(file_ids) != len(set(file_ids)):
        raise ValueError("Compaction refuses duplicate active file IDs")
    if not file_ids:
        return {"state": "not_needed", "sourceGenerations": len(selected)}
    if shutil.disk_usage(root).free < len(file_ids) * DIMENSION * 8 + 16 * 1024 * 1024:
        raise OSError("Insufficient free space for compaction")
    identifier = str(uuid.uuid4())
    directory = (root / "libraries" / library_id / "generations" / identifier).resolve()
    if not directory.is_relative_to(root):
        raise ValueError("Compaction output escaped data directory")
    directory.mkdir(parents=True, exist_ok=False)
    with unpublished_output(database, root, directory, identifier):
        return _publish_compaction(database, library_id, directory, identifier, selected, file_ids,
                                   before_publish, background_checkpoint, cancel_checkpoint)


def _publish_compaction(database, library_id, directory, identifier, selected, file_ids,
                        before_publish, background_checkpoint, cancel_checkpoint):
    matrix_path = directory / "vectors.bin"
    with matrix_path.open("xb") as stream:
        for generation, path, signature, rows in selected:
            checkpoint()
            if background_checkpoint is not None:
                background_checkpoint()
            if fingerprint(path) != signature:
                raise ValueError("Compaction source changed")
            matrix = np.fromfile(path, dtype="<f4").reshape(generation["row_count"], DIMENSION)
            positions = np.asarray([position for position, file_id in rows], dtype=np.int64)
            values = matrix[positions]
            if not np.all(np.isfinite(values)):
                raise ValueError("Compaction source contains non-finite vectors")
            stream.write(values.tobytes())
        stream.flush()
        os.fsync(stream.fileno())
    ids_path = directory / "local_ids.json"
    write_synced(ids_path, json.dumps(file_ids).encode("utf8"))
    write_synced(directory / "manifest.json", json.dumps({
        "embeddingSpaceId": SPACE, "dimension": DIMENSION, "rowCount": len(file_ids),
        "compactionVersion": 1, "sourceGenerations": [item[0]["id"] for item in selected],
    }).encode("utf8"))
    if matrix_path.stat().st_size != len(file_ids) * DIMENSION * 4:
        raise ValueError("Incomplete compacted matrix")
    if before_publish is not None:
        before_publish()
    if background_checkpoint is not None:
        background_checkpoint()
    checkpoint()
    with connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = {}
        selected_ids = [generation["id"] for generation, path, signature, rows in selected]
        for offset in range(0, len(selected_ids), 500):
            batch = selected_ids[offset:offset + 500]
            statement = GENERATION_QUERY.replace(" ORDER BY g.id", " AND g.id IN (" + ",".join("?" for _ in batch) + ") ORDER BY g.id")
            current.update((row["id"], dict(row)) for row in connection.execute(statement, [library_id, *batch]))
        for generation, path, signature, rows in selected:
            checkpoint()
            if current.get(generation["id"]) != generation or fingerprint(path) != signature:
                raise ValueError("Compaction source changed before publication")
        connection.execute(
            "INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at,activated_at) "
            "VALUES(?,?,?,?,'building',?,?,?,?,?)",
            (identifier, library_id, SPACE, DIMENSION, len(file_ids), str(matrix_path), str(ids_path), now(), now()))
        for offset in range(0, len(file_ids), 512):
            checkpoint()
            if cancel_checkpoint is not None:
                cancel_checkpoint()
            connection.executemany("INSERT INTO vector_rows VALUES(?,?,?)", [
                (identifier, position, file_ids[position]) for position in range(offset, min(offset + 512, len(file_ids)))])
        for generation, path, signature, rows in selected:
            connection.execute("UPDATE vector_generations SET state='retired' WHERE id=?", (generation["id"],))
        connection.execute("UPDATE vector_generations SET state='active' WHERE id=?", (identifier,))
        checkpoint()
        if cancel_checkpoint is not None:
            cancel_checkpoint()
    return {"state": "completed", "generationId": identifier, "sourceGenerations": len(selected),
            "rows": len(file_ids), "bytes": matrix_path.stat().st_size}

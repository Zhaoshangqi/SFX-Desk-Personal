import json
import sqlite3
from contextlib import closing
from pathlib import Path, PureWindowsPath


def imported_libraries(connection, data_root):
    root = (Path(data_root) / "libraries").resolve()
    result = []
    for row in connection.execute("SELECT g.id,g.library_id,g.row_count,g.matrix_path,l.file_count FROM vector_generations g JOIN libraries l ON l.id=g.library_id WHERE g.state='active' AND g.library_id LIKE 'ss-%'"):
        directory = Path(row["matrix_path"]).resolve().parent
        if not directory.is_relative_to(root):
            continue
        try:
            meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
            source_id = meta.get("lib_id")
            if isinstance(source_id, str) and source_id:
                result.append({"sourceLibraryId": source_id, "libraryId": row["library_id"],
                               "files": row["file_count"], "vectors": row["row_count"]})
        except (OSError, ValueError, AttributeError):
            continue
    return result


def reuse_completed_import(connection, data_root, library_id, source, meta, model_hashes, before):
    from .desktop_store import digest, fingerprint
    generations = connection.execute("SELECT * FROM vector_generations WHERE library_id=? AND state='active'", (library_id,)).fetchall()
    if len(generations) != 1:
        return None
    generation = generations[0]
    root = (Path(data_root) / "libraries" / library_id / "generations").resolve()
    directory = (root / generation["id"]).resolve()
    if not directory.is_relative_to(root) or Path(generation["matrix_path"]).resolve() != directory / "vectors.bin" or Path(generation["ids_path"]).resolve() != directory / "local_ids.json":
        return None
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if (manifest.get("modelHashes") != model_hashes or manifest.get("rowCount") != meta["searchable_count"]
                or generation["row_count"] != meta["searchable_count"] or generation["dimension"] != 512
                or generation["embedding_space_id"] != meta["embedding_space_id"]):
            return None
        checksums = manifest.get("sourceChecksums", {})
        for name in ("meta.json", "ids.txt", "vectors.bin", "soundseeker.db"):
            expected = checksums.get(name)
            if not isinstance(expected, str) or digest(source / name) != expected or digest(directory / name) != expected:
                return None
        local_ids = json.loads((directory / "local_ids.json").read_text(encoding="utf-8"))
        if not isinstance(local_ids, list) or len(local_ids) != generation["row_count"] or any(type(file_id) is not int or file_id <= 0 for file_id in local_ids):
            return None
        source_ids = (directory / "ids.txt").read_text(encoding="utf-8").splitlines()
        mapped = [tuple(row) for row in connection.execute("SELECT v.row_index,v.file_id,d.source_id,a.library_id FROM vector_rows v "
                                                         "JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=v.file_id "
                                                         "WHERE v.generation_id=? ORDER BY v.row_index", (generation["id"],))]
        if len(source_ids) != len(local_ids) or mapped != [(index, file_id, source_id, library_id) for index, (file_id, source_id) in enumerate(zip(local_ids, source_ids))]:
            return None
        with closing(sqlite3.connect((directory / "soundseeker.db").as_uri() + "?mode=ro&immutable=1", uri=True)) as snapshot:
            expected_paths = {str(PureWindowsPath(row[0])): row[1] for row in snapshot.execute("SELECT file_path,id FROM audio_files")}
        matched = 0
        for row in connection.execute("SELECT a.path,d.source_id,a.available FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id WHERE a.library_id=?", (library_id,)):
            if row[0] in expected_paths:
                if row[1] != expected_paths[row[0]] or row[2] != 1:
                    return None
                matched += 1
            elif row[2] != 0:
                return None
        if matched != meta["count"] or len(expected_paths) != meta["count"]:
            return None
        invalid_fts = connection.execute("SELECT 1 FROM audio_files a JOIN audio_details d ON d.file_id=a.id LEFT JOIN detail_fts f ON f.rowid=a.id "
                                         "WHERE a.library_id=? AND a.available=1 AND (f.rowid IS NULL OR f.file_name IS NOT a.file_name "
                                         "OR f.path IS NOT a.path OR f.description IS NOT d.description OR f.keywords IS NOT d.keywords "
                                         "OR f.category IS NOT (coalesce(d.ucs_catid,'')||' '||coalesce(d.ucs_category,'')||' '||coalesce(d.ucs_subcategory,'')||' '||coalesce(d.collection,'')||' '||coalesce(d.vendor,''))) LIMIT 1", (library_id,)).fetchone()
        if invalid_fts:
            return None
        if before != fingerprint(source):
            raise ValueError("Source index changed during reuse validation")
        return {"libraryId": library_id, "generationId": generation["id"], "files": meta["count"],
                "vectors": meta["searchable_count"], "unsearchable": meta["count"] - meta["searchable_count"],
                "sourceUnchanged": True, "reused": True}
    except (OSError, json.JSONDecodeError, TypeError, KeyError, AttributeError, sqlite3.Error):
        return None

import json
from pathlib import PureWindowsPath

from .audio_discovery import is_reserved_indexed_audio


FIELDS = ("source_id", "duration_ms", "sample_rate", "channels", "description", "keywords", "vendor", "collection",
          "ucs_catid", "ucs_category", "ucs_subcategory", "ucs_confidence", "metadata_json")
DETAIL_SQL = ("INSERT INTO audio_details(file_id," + ",".join(FIELDS) + ") VALUES (" + ",".join("?" for _ in range(14))
              + ") ON CONFLICT(file_id) DO UPDATE SET " + ",".join(f"{field}=excluded.{field}" for field in FIELDS))


def import_metadata(connection, snapshot, library_id):
    from .desktop_store import now
    cursor = snapshot.execute("SELECT * FROM audio_files")
    id_map = {}
    connection.execute("CREATE TEMP TABLE import_seen_files(id INTEGER PRIMARY KEY)")
    while records := cursor.fetchmany(500):
        paths = [PureWindowsPath(row["file_path"]) for row in records]
        # Keep imported vector IDs aligned with their source rows, even for hidden sidecars.
        connection.executemany("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at,available) "
                               "VALUES(?,?,?,?,?,?,?,0,?,?) ON CONFLICT(path) DO UPDATE SET file_name=excluded.file_name,size_bytes=excluded.size_bytes,available=excluded.available",
                               [(library_id, str(path), row["file_name"], path.stem, path.suffix.lstrip('.').lower(), str(path.parent), row["file_size"] or 0, now(),
                                 int(not is_reserved_indexed_audio(str(path), row["file_name"])))
                                for row, path in zip(records, paths)])
        files = {row["path"]: row for row in connection.execute("SELECT id,library_id,path,file_name FROM audio_files WHERE path IN ("
                                                              + ",".join("?" for _ in paths) + ")", [str(path) for path in paths])}
        details = {}
        for row, path in zip(records, paths):
            file = files[str(path)]
            if file["library_id"] != library_id:
                raise ValueError("Source file overlaps an existing library")
            file_id = file["id"]
            id_map[row["id"]] = file_id
            metadata = {key: row[key] for key in row.keys() if not isinstance(row[key], bytes)}
            values = (row["id"], row["duration_ms"], row["sample_rate"], row["channels"], row["sm_description"] or row["ucs_description"] or "",
                      row["sm_keywords"] or row["search_text"] or "", row["vendor"] or row["ixml_vendor"] or "", row["library_name"] or "",
                      row["cls_ucs_catid"] or "", row["derived_ucs_category"] or row["cls_ucs_category"] or "", row["derived_ucs_subcategory"] or "",
                      row["cls_ucs_confidence"], json.dumps(metadata, ensure_ascii=False))
            category = " ".join(str(value or "") for value in (values[8], values[9], values[10], values[7], values[6]))
            details[file_id] = ((file_id, *values), (file_id, file["file_name"], values[4], values[5], category, str(path)))
        connection.executemany(DETAIL_SQL, [entry[0] for entry in details.values()])
        connection.execute("DELETE FROM detail_fts WHERE rowid IN (" + ",".join("?" for _ in details) + ")", list(details))
        connection.executemany("INSERT INTO detail_fts(rowid,file_name,description,keywords,category,path) VALUES(?,?,?,?,?,?)", [entry[1] for entry in details.values()])
        connection.executemany("INSERT OR IGNORE INTO import_seen_files VALUES(?)", [(file_id,) for file_id in details])
    connection.execute("UPDATE audio_files SET available=0 WHERE library_id=? AND available!=0 AND id NOT IN (SELECT id FROM import_seen_files)", (library_id,))
    return id_map

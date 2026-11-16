import json

import soundfile as sf

from .desktop_store import connect, now, put_details
from .audio import probe_audio_with_ffmpeg, resolve_ffmpeg
from .embedded_metadata import VERSION


METADATA_VERSION = VERSION
TEXT_FIELDS = ("description", "keywords", "vendor", "collection")
TECHNICAL_FIELDS = ("duration_ms", "sample_rate", "channels")


def complete_technical(details):
    return all(isinstance(details[field], (int, float)) and details[field] > 0
               for field in TECHNICAL_FIELDS)


def metadata_dict(raw):
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def load_metadata_snapshot(database, paths):
    snapshot = {str(path): (None, None) for path in paths}
    names = list(snapshot)
    if not names:
        return snapshot
    with connect(database) as connection:
        for offset in range(0, len(names), 400):
            batch = names[offset:offset + 400]
            placeholders = ','.join('?' for path in batch)
            rows = connection.execute(f"SELECT a.path,a.id,a.library_id,a.size_bytes,a.modified_ns,a.available,d.metadata_json,d.duration_ms,d.sample_rate,d.channels,c.state AS component_state,c.version AS component_version FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id LEFT JOIN component_state c ON c.audio_file_id=a.id AND c.component='metadata' WHERE a.path IN ({placeholders})", batch)
            for row in rows:
                snapshot[row['path']] = (dict(row), {'state': row['component_state'], 'version': row['component_version']})
    return snapshot


def prepare_file(database, library_id, path, reader, check_cancel, *, existing_snapshot=None):
    check_cancel()
    stat = path.stat()
    before = (stat.st_size, stat.st_mtime_ns)
    if existing_snapshot is None:
        existing_snapshot = load_metadata_snapshot(database, [path])[str(path)]
    existing, component = existing_snapshot
    if existing and existing["library_id"] != library_id:
        return {"path": path, "foreign": True}
    unchanged = existing and (existing["size_bytes"], existing["modified_ns"]) == before
    receipt = metadata_dict(existing["metadata_json"]).get("embedded_metadata", {}) if existing else {}
    reusable = (unchanged and component and component["version"] == METADATA_VERSION
                and component["state"] in ("extracted", "empty", "unsupported")
                and isinstance(receipt, dict) and receipt.get("version") == METADATA_VERSION
                and receipt.get("source") == list(before)
                and receipt.get("technical_complete") is True and complete_technical(existing))
    result = {"path": path, "before": before, "unchanged": bool(unchanged), "reused": bool(reusable),
              "source_changed": bool(existing and (existing["size_bytes"] != before[0] or existing["modified_ns"] not in (0, before[1]))),
              "technical": {}, "error": None, "extraction": receipt if reusable else None}
    if reusable:
        return result
    cancellation = None

    def checkpoint():
        nonlocal cancellation
        try:
            check_cancel()
        except BaseException as error:
            cancellation = error
            raise

    try:
        result["extraction"] = reader(path, check_cancel=checkpoint)
        if result["extraction"].get("state") not in ("extracted", "empty", "unsupported"):
            raise ValueError("Metadata reader returned an invalid state")
    except (OSError, ValueError, RuntimeError) as error:
        if error is cancellation:
            raise
        result["error"] = str(error)[:512]
        result["extraction"] = {"state": "failed", "fields": {}, "provenance": {}, "warnings": []}
    try:
        info = sf.info(path)
        result["technical"] = {"duration_ms": round(info.duration * 1000), "sample_rate": info.samplerate, "channels": info.channels}
    except (RuntimeError, sf.SoundFileError):
        result["technical"] = result["extraction"].get("technical", {})
        if not result["technical"]:
            ffmpeg = resolve_ffmpeg()
            if ffmpeg is not None:
                try:
                    probe = probe_audio_with_ffmpeg(path, ffmpeg, check_cancel=checkpoint)
                    result["technical"] = probe["technical"]
                    result["extraction"].setdefault("warnings", []).extend(probe["warnings"])
                except (OSError, ValueError, RuntimeError) as error:
                    if error is cancellation:
                        raise
                    result["error"] = result["error"] or str(error)[:512]
    check_cancel()
    after = path.stat()
    if before != (after.st_size, after.st_mtime_ns):
        raise ValueError("文件在读取元数据期间发生变化，请重试")
    return result


def persist_file(connection, library_id, prepared):
    path = prepared["path"]
    if prepared.get("foreign"):
        return None
    stat = prepared['_stat_reader']() if '_stat_reader' in prepared else path.stat()
    if prepared["before"] != (stat.st_size, stat.st_mtime_ns):
        raise ValueError("文件在保存元数据前发生变化，请重试")
    existing = connection.execute("SELECT id,library_id,available FROM audio_files WHERE path=?", (str(path),)).fetchone()
    prepared['inserted'] = existing is None
    if existing and existing["library_id"] != library_id:
        return None
    if prepared["reused"] and existing:
        if not existing["available"]:
            connection.execute("UPDATE audio_files SET available=1 WHERE id=?", (existing["id"],))
        return existing["id"]
    file_id = connection.execute("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size_bytes=excluded.size_bytes,modified_ns=excluded.modified_ns,available=1 RETURNING id",
        (library_id, str(path), path.name, path.stem, path.suffix.lstrip('.').lower(), str(path.parent), *prepared["before"], now())).fetchone()[0]
    previous = connection.execute("SELECT * FROM audio_details WHERE file_id=?", (file_id,)).fetchone()
    details = dict(previous) if previous else {}
    details.update({field: prepared["technical"].get(field) for field in TECHNICAL_FIELDS})
    metadata = metadata_dict(details.get("metadata_json"))
    if prepared["source_changed"]:
        details.update(ucs_catid="", ucs_category="", ucs_subcategory="", ucs_confidence=None)
        metadata.pop("ucs_classifier", None)
    old_receipt = metadata.get("embedded_metadata", {})
    owned_fields = old_receipt.get("applied", {}) if isinstance(old_receipt, dict) else {}
    extraction = prepared["extraction"]
    fields = extraction.get("fields", {})
    applied = dict(owned_fields)
    if extraction["state"] in ("extracted", "empty"):
        applied = {}
        for field in TEXT_FIELDS:
            if not details.get(field) or field in owned_fields and details[field] == owned_fields[field]:
                details[field] = fields.get(field, "")
                applied[field] = details[field]
    metadata["embedded_metadata"] = {"version": METADATA_VERSION, "source": list(prepared["before"]),
        "state": extraction["state"], "fields": fields, "provenance": extraction.get("provenance", {}),
        "warnings": extraction.get("warnings", []), "applied": applied, "error": prepared["error"],
        "technical_complete": complete_technical(details)}
    details["metadata_json"] = json.dumps(metadata, ensure_ascii=False)
    put_details(connection, file_id, details)
    connection.execute("INSERT OR REPLACE INTO component_state(audio_file_id,component,state,version,last_error_code) VALUES(?,'metadata',?,?,?)",
                       (file_id, extraction["state"], METADATA_VERSION, prepared["error"]))
    return file_id

from __future__ import annotations

import json
import heapq
import sqlite3
from contextlib import closing, nullcontext
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import request_context
from .catalog_search_revision import trusted_search_revision
from .desktop_store import now
from .library_workspaces import LibraryWorkspaces, MAX_STATE_BYTES, SETTINGS_KEY
from .organization import require_library_ids
from .request_context import RequestCancelled, checkpoint


KEY = "startup_catalog_v2"
MAX_BYTES = 2 * 1024 * 1024
PAGE_SIZE = 200
SCHEMA_SQL = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE name NOT GLOB 'sqlite_*' ORDER BY name"


@dataclass(frozen=True)
class CatalogBinding:
    revision: bytes
    schema_version: int
    workspace_settings: str | None
    library_ids: tuple[str, ...] | None


def _schema(connection):
    return tuple((kind, name, table, " ".join(sql.split()) if sql is not None else None)
                 for kind, name, table, sql in connection.execute(SCHEMA_SQL))


@lru_cache(maxsize=1)
def _canonical_schema():
    with closing(sqlite3.connect(":memory:")) as connection:
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript(Path(__file__).with_name(name).read_text())
        connection.executescript("""
            CREATE TABLE layer_projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,project_json TEXT NOT NULL,revision INTEGER NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE render_jobs(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,state TEXT NOT NULL,request_json TEXT NOT NULL,result_json TEXT,error TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE effect_presets(name TEXT PRIMARY KEY,effects_json TEXT NOT NULL,updated_at TEXT NOT NULL, revision TEXT NOT NULL DEFAULT '');
            CREATE TABLE personal_restore_events(token TEXT PRIMARY KEY,result_json TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE personal_revision_highwater(table_name TEXT NOT NULL,id TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(table_name,id));
        """)
        for table in ("collections", "layer_projects"):
            for operation in ("INSERT", "UPDATE", "DELETE"):
                source = "old" if operation == "DELETE" else "new"
                timing = "BEFORE" if operation == "DELETE" else "AFTER"
                connection.execute(f"""CREATE TRIGGER personal_revision_{table}_{operation}
                    {timing} {operation} ON {table} BEGIN
                    INSERT INTO personal_revision_highwater VALUES('{table}',{source}.id,{source}.revision)
                    ON CONFLICT(table_name,id) DO UPDATE SET revision=max(personal_revision_highwater.revision,excluded.revision);
                    END""")
        return _schema(connection)


def _binding(connection):
    token = trusted_search_revision(connection)
    if token is None or _schema(connection) != _canonical_schema():
        return None
    if connection.execute("SELECT 1 FROM temp.sqlite_schema LIMIT 1").fetchone() is not None:
        return None
    row = connection.execute(
        "SELECT CASE WHEN typeof(value_json)='text' AND length(CAST(value_json AS BLOB))<=? "
        "THEN value_json END FROM main.app_settings WHERE key=?", (MAX_STATE_BYTES, SETTINGS_KEY),
    ).fetchone()
    if row is not None and row[0] is None:
        return None
    raw = None if row is None else row[0]
    state = LibraryWorkspaces._read(connection)
    selected = None
    if state["activeId"] is not None:
        group = LibraryWorkspaces._find(state, state["activeId"])
        require_library_ids(connection, group["libraryIds"])
        selected = tuple(group["libraryIds"])
    return CatalogBinding(token[0], token[1], raw, selected)


def capture(connection, options, *, limit, offset, has_parent):
    try:
        checkpoint()
        if (options.get("query") != "" or options.get("mode") != "hybrid"
                or options.get("sort") != "relevance" or limit != PAGE_SIZE or offset != 0 or has_parent
                or options.get("referenceId") is not None or options.get("externalReference") is not None
                or options.get("personalizationMode", "neutral") != "neutral"
                or options.get("retrievalPolicy") is not None):
            return None
        filters = options.get("filters", {})
        if not isinstance(filters, dict) or set(filters) - {"libraryIds"}:
            return None
        captured = _binding(connection)
        if captured is None:
            return None
        expected = {} if captured.library_ids is None else {"libraryIds": list(captured.library_ids)}
        return captured if filters == expected else None
    except RequestCancelled:
        raise
    except Exception:
        return None


def _encode(captured, page):
    results, total = page.get("results"), page.get("total")
    if (not isinstance(results, list) or type(total) is not int or total < 0
            or len(results) != min(total, PAGE_SIZE) or page.get("totalIsExact") is not True
            or page.get("hasMore") is not (total > len(results)) or page.get("warning") is not None):
        return None
    identifiers = set()
    for record in results:
        if (not isinstance(record, dict) or type(record.get("id")) is not int or record["id"] <= 0
                or record["id"] in identifiers or record.get("available") is not True
                or not isinstance(record.get("libraryId"), str) or not record["libraryId"]
                or captured.library_ids is not None and record["libraryId"] not in captured.library_ids):
            return None
        identifiers.add(record["id"])
    payload = {"version": 1, "revision": captured.revision.hex().upper(), "schemaVersion": captured.schema_version,
               "workspaceSettings": captured.workspace_settings, "results": results, "total": total}
    chunks = []
    size = 0
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for chunk in encoder.iterencode(payload):
        checkpoint()
        if len(chunk) > MAX_BYTES:
            return None
        encoded = chunk.encode("utf-8")
        size += len(encoded)
        if size > MAX_BYTES:
            return None
        chunks.append(encoded)
    return b"".join(chunks).decode("utf-8")


def _publish(database, captured, page):
    checkpoint()
    if not isinstance(captured, CatalogBinding):
        return False
    payload = _encode(captured, page)
    if payload is None:
        return False
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=rw", uri=True, timeout=0)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        if _binding(connection) != captured:
            return False
        checkpoint()
        connection.execute(
            "INSERT INTO main.app_settings(key,value_json,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
            (KEY, payload, now()),
        )
        context = request_context._current.get()
        with context.lock if context is not None else nullcontext():
            checkpoint()
            connection.commit()
    return True


def publish(database, captured, page):
    try:
        return _publish(database, captured, page)
    except RequestCancelled:
        raise
    except Exception:
        return False


def _current_cache(connection, captured):
    row = connection.execute(
        "SELECT CASE WHEN typeof(value_json)='text' AND length(CAST(value_json AS BLOB))<=? "
        "THEN value_json END FROM main.app_settings WHERE key=?", (MAX_BYTES, KEY),
    ).fetchone()
    if row is None or row[0] is None:
        return False
    try:
        payload = json.loads(row[0])
        if (not isinstance(payload, dict) or set(payload) != {
                "version", "revision", "schemaVersion", "workspaceSettings", "results", "total"}
                or type(payload["version"]) is not int or payload["version"] != 1
                or payload["revision"] != captured.revision.hex().upper()
                or payload["schemaVersion"] != captured.schema_version
                or payload["workspaceSettings"] != captured.workspace_settings):
            return False
        return _encode(captured, {"results": payload["results"], "total": payload["total"],
                                  "hasMore": payload["total"] > PAGE_SIZE, "totalIsExact": True}) is not None
    except (ValueError, TypeError, KeyError, RecursionError):
        return False


def _seed(service):
    checkpoint()
    address = Path(service.database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(address, uri=True, timeout=0)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        captured = _binding(connection)
        if captured is None or _current_cache(connection, captured):
            return False
        filters = {} if captured.library_ids is None else {"libraryIds": list(captured.library_ids)}
        where, parameters = service._filters(filters)
        catalog = {}
        cursor = connection.execute("SELECT a.id,a.file_name FROM audio_files a WHERE " + where, parameters)
        while rows := cursor.fetchmany(500):
            checkpoint()
            catalog.update(rows)
        with service.primary_eligibility_cache.scope(connection) as scope:
            allowed = service.primary_eligibility_cache.eligible_ids(connection, scope, catalog, full_browse=not filters)
        checkpoint()
        if len(allowed) > service.search_sessions.max_rows:
            return False
        selected = heapq.nsmallest(PAGE_SIZE, allowed, key=lambda file_id: (catalog[file_id].casefold(), file_id))
        records = []
        for file_id in selected:
            checkpoint()
            records.append({**service._record(connection, file_id), "keywordScore": None, "semanticScore": None})
        page = {"results": records, "total": len(allowed), "hasMore": len(allowed) > PAGE_SIZE, "totalIsExact": True}
    return publish(service.database, captured, page)


def seed(service):
    try:
        return _seed(service)
    except RequestCancelled:
        raise
    except Exception:
        return False

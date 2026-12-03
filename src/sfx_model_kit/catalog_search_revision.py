from __future__ import annotations

import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path


_TABLES = ("schema_migrations", "audio_files", "audio_details",
           "catalog_keyword_revisions", "catalog_search_revisions")
_PLACEHOLDERS = ",".join("?" for name in _TABLES)
_OBJECTS = (
    f"name COLLATE NOCASE IN ({_PLACEHOLDERS}) OR "
    f"(type='trigger' AND tbl_name COLLATE NOCASE IN ({_PLACEHOLDERS}))"
)
_SCHEMA_QUERY = f"SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE {_OBJECTS} ORDER BY name"


def schema_definitions(rows) -> tuple:
    # Rust's include_str preserves checkout line endings; Python's read_text does not.
    return tuple((kind, name, table, sql.replace("\r\n", "\n") if sql is not None else None)
                 for kind, name, table, sql in rows)


@lru_cache(maxsize=1)
def _canonical_schema() -> tuple:
    with closing(sqlite3.connect(":memory:")) as connection:
        for filename in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript(Path(__file__).with_name(filename).read_text())
        return tuple(connection.execute(_SCHEMA_QUERY, _TABLES * 2))


def trusted_search_revision(connection: sqlite3.Connection) -> tuple[bytes, int] | None:
    """Return a catalog token within the caller's pinned snapshot; callers own database identity."""
    if not connection.in_transaction:
        return None
    try:
        if connection.execute(
            f"SELECT 1 FROM temp.sqlite_schema WHERE {_OBJECTS} LIMIT 1", _TABLES * 2
        ).fetchone() is not None:
            return None
        actual = schema_definitions(connection.execute(_SCHEMA_QUERY, _TABLES * 2))
        if actual != _canonical_schema():
            return None
        versions = connection.execute(
            "SELECT version,applied_at FROM main.schema_migrations ORDER BY version LIMIT 9"
        ).fetchall()
        if len(versions) != 8 or any(
            type(version) is not int or version != position
            or not isinstance(applied_at, str) or not applied_at.strip()
            for position, (version, applied_at) in enumerate(versions, 1)
        ):
            return None
        rows = connection.execute("SELECT id,revision FROM main.catalog_search_revisions LIMIT 2").fetchall()
        if len(rows) != 1 or type(rows[0][0]) is not int or rows[0][0] != 1:
            return None
        revision = rows[0][1]
        if type(revision) is not bytes or len(revision) != 16:
            return None
        schema_version = connection.execute("PRAGMA main.schema_version").fetchone()[0]
        if type(schema_version) is not int:
            return None
        return revision, schema_version
    except (sqlite3.Error, OSError, ValueError, TypeError, IndexError):
        return None

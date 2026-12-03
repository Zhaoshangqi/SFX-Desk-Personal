from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import sqlite3
import sys
from threading import RLock

from .catalog_search_revision import schema_definitions
from .keyword_refinement import PROJECTION_POLICY, keyword_text
from .request_context import checkpoint


OBJECT_NAMES = (
    "catalog_keyword_revisions", "catalog_keyword_file_insert", "catalog_keyword_file_delete", "catalog_keyword_file_update",
    "catalog_keyword_details_insert", "catalog_keyword_details_delete", "catalog_keyword_details_update",
)
OBJECT_SQL = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE name IN (?,?,?,?,?,?,?) ORDER BY name"
MAX_ROWS = 200_000
MAX_BYTES = 128 * 1024 * 1024


@lru_cache(maxsize=1)
def expected_schema():
    script = Path(__file__).with_name("desktop_schema.sql").read_text(encoding="utf-8")
    marker = "VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
    fragment = script.split(marker, 1)[1].split("INSERT OR IGNORE INTO schema_migrations", 1)[0]
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript("""
            CREATE TABLE audio_files(id INTEGER PRIMARY KEY,file_name TEXT NOT NULL);
            CREATE TABLE audio_details(file_id INTEGER PRIMARY KEY,description TEXT,keywords TEXT,
                ucs_category TEXT,ucs_subcategory TEXT,metadata_json TEXT);
        """)
        connection.executescript(fragment)
        observed = tuple(tuple(row) for row in connection.execute(OBJECT_SQL, OBJECT_NAMES))
        if len(observed) != len(OBJECT_NAMES):
            raise ValueError("关键词缓存规范缺少 schema7 对象")
        return observed


def trusted_schema(connection):
    try:
        shadowed = connection.execute(
            "SELECT 1 FROM temp.sqlite_schema WHERE name IN ('audio_files','audio_details','schema_migrations','catalog_keyword_revisions') LIMIT 1"
        ).fetchone()
        if shadowed is not None or schema_definitions(connection.execute(OBJECT_SQL, OBJECT_NAMES)) != expected_schema():
            return None
        versions = connection.execute("SELECT version,applied_at FROM main.schema_migrations ORDER BY version LIMIT 9").fetchall()
        if len(versions) not in (7, 8) or any(type(row[0]) is not int or row[0] != index + 1
                                     or not isinstance(row[1], str) or not row[1].strip() for index, row in enumerate(versions)):
            return None
        required = {
            "audio_files": {"id": ("INTEGER", 1), "file_name": ("TEXT", 0)},
            "audio_details": {"file_id": ("INTEGER", 1), "description": ("TEXT", 0), "keywords": ("TEXT", 0),
                              "ucs_category": ("TEXT", 0), "ucs_subcategory": ("TEXT", 0), "metadata_json": ("TEXT", 0)},
        }
        for table, definitions in required.items():
            columns = {row[1]: (row[2].upper(), row[5]) for row in connection.execute(f"PRAGMA main.table_info({table})")}
            if any(columns.get(name) != definition for name, definition in definitions.items()):
                return None
        return connection.execute("PRAGMA main.schema_version").fetchone()[0], PROJECTION_POLICY
    except (sqlite3.Error, ValueError, IndexError, OSError):
        return None


@dataclass(frozen=True, slots=True)
class _Entry:
    revision: bytes
    text: str
    charge: int


@lru_cache(maxsize=32)
def _container_reservation(max_rows, max_bytes):
    minimum = sum(sys.getsizeof(value) for value in (1, bytes(16), "", 0, _Entry(bytes(16), "", 0)))
    maximum = min(max_rows, max_bytes // minimum)
    probe = {file_id: None for file_id in range(maximum)}
    return maximum, sys.getsizeof(probe)


@dataclass(slots=True)
class ProjectionScope:
    owner: object
    connection: sqlite3.Connection
    epoch: int
    trusted: bool
    active: bool = True


class KeywordProjectionCache:
    def __init__(self, database, max_rows=MAX_ROWS, max_bytes=MAX_BYTES):
        if type(max_rows) is not int or type(max_bytes) is not int or max_rows < 0 or max_bytes < 0:
            raise ValueError("关键词缓存容量无效")
        self.database = Path(database).resolve()
        self.max_rows = min(max_rows, MAX_ROWS)
        self.max_bytes = min(max_bytes, MAX_BYTES)
        self._admission_rows, self.container_reservation_bytes = _container_reservation(self.max_rows, self.max_bytes)
        self._lock = RLock()
        self._owner = object()
        self._entries = {}
        self._payload_bytes = 0
        self._proof = None
        self._epoch = 0
        self._saturated = False
        self._closed = False
        self._statistics = {"hits": 0, "misses": 0, "projectedRows": 0, "heavyRows": 0, "admittedRows": 0,
                            "bypassedRows": 0, "peakProjectedBuildBytes": 0, "peakWorkingSetBytes": 0, "workingSetResets": 0}

    @property
    def retained_rows(self):
        with self._lock:
            return len(self._entries)

    @property
    def retained_bytes(self):
        with self._lock:
            return self._payload_bytes + sys.getsizeof(self._entries) if self._entries else 0

    @property
    def statistics(self):
        with self._lock:
            return dict(self._statistics)

    def _clear(self):
        self._entries = {}
        self._payload_bytes = 0
        self._epoch += 1
        self._saturated = False

    def clear(self):
        with self._lock:
            self._clear()
            self._proof = None

    def close(self):
        with self._lock:
            self._closed = True
            self._clear()
            self._proof = None

    @contextmanager
    def scope(self, connection, requested_ids=()):
        checkpoint()
        if not connection.in_transaction:
            raise ValueError("关键词缓存必须使用已固定的目录事务")
        main = next((row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main"), None)
        if not main or Path(main).resolve() != self.database:
            raise ValueError("关键词缓存不能跨目录使用")
        proof = trusted_schema(connection)
        checkpoint()
        with self._lock:
            if self._closed:
                proof = None
            if proof != self._proof:
                self._clear()
                self._proof = proof
            saturated = self._saturated
            existing_ids = frozenset(self._entries) if saturated else None
            if existing_ids is not None:
                self._statistics["peakWorkingSetBytes"] = max(self._statistics["peakWorkingSetBytes"], sys.getsizeof(existing_ids))
            epoch = self._epoch
        if saturated and existing_ids and len(requested_ids) and not any(int(file_id) in existing_ids for file_id in requested_ids):
            checkpoint()
            with self._lock:
                if self._epoch == epoch:
                    self._clear()
                    self._statistics["workingSetResets"] += 1
                    epoch = self._epoch
        scope = ProjectionScope(self._owner, connection, epoch, proof is not None)
        try:
            yield scope
        finally:
            scope.active = False

    def project(self, connection, scope, revisions):
        checkpoint()
        if (not isinstance(scope, ProjectionScope) or scope.owner is not self._owner or scope.connection is not connection
                or not scope.active or not connection.in_transaction):
            raise ValueError("关键词缓存范围已结束或不属于当前事务")
        if not isinstance(revisions, dict) or len(revisions) > 500 or any(type(file_id) is not int or file_id <= 0 for file_id in revisions):
            raise ValueError("关键词缓存一次最多读取500个有效素材")
        results, missing = {}, {}
        with self._lock:
            for file_id, revision in revisions.items():
                checkpoint()
                usable = not self._closed and scope.trusted and scope.epoch == self._epoch and type(revision) is bytes and len(revision) == 16
                entry = self._entries.get(file_id)
                if usable and entry is not None and entry.revision == revision:
                    results[file_id] = entry.text
                else:
                    missing[file_id] = (revision if usable else None, entry)
            self._statistics["hits"] += len(results)
            self._statistics["misses"] += len(missing)
        if not missing:
            return results
        checkpoint()
        file_ids = sorted(missing)
        statement = ("SELECT a.id,a.file_name,d.description,d.keywords,d.ucs_category,d.ucs_subcategory,d.metadata_json "
                     "FROM main.audio_files a LEFT JOIN main.audio_details d ON d.file_id=a.id WHERE a.id IN ("
                     + ",".join("?" for _ in file_ids) + ")")
        records = list(connection.execute(statement, file_ids))
        checkpoint()
        if len(records) != len(missing):
            raise ValueError("关键词缓存读取的素材集合发生变化，未发布部分结果")
        with self._lock:
            self._statistics["heavyRows"] += len(records)
        pending = []
        build_bytes = 0
        for record in records:
            checkpoint()
            file_id, file_name, description, keywords, category, subcategory, raw = record
            metadata = json.loads(raw) if raw else {}
            text = keyword_text(file_name, metadata, {"description": description, "keywords": keywords,
                                                      "ucs_category": category, "ucs_subcategory": subcategory})
            revision, previous = missing[file_id]
            charge = sys.getsizeof(file_id) + sys.getsizeof(revision) + sys.getsizeof(text) + sys.getsizeof(0)
            build_bytes += charge
            with self._lock:
                self._statistics["projectedRows"] += 1
                self._statistics["peakProjectedBuildBytes"] = max(self._statistics["peakProjectedBuildBytes"], build_bytes)
            checkpoint()
            results[file_id] = text
            if revision is not None:
                charge += sys.getsizeof(_Entry(revision, text, charge))
                pending.append((file_id, previous, _Entry(revision, text, charge)))
        checkpoint()
        with self._lock:
            checkpoint()
            if not self._closed and scope.epoch == self._epoch:
                for file_id, previous, entry in pending:
                    current = self._entries.get(file_id)
                    if current is not previous:
                        continue
                    payload = self._payload_bytes - (current.charge if current is not None else 0) + entry.charge
                    if (current is None and len(self._entries) >= self._admission_rows) or payload + self.container_reservation_bytes > self.max_bytes:
                        self._saturated = True
                        self._statistics["bypassedRows"] += 1
                        continue
                    self._entries[file_id] = entry
                    self._payload_bytes = payload
                    self._statistics["admittedRows"] += 1
        return results

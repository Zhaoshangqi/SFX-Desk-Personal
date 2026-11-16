from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
import sqlite3
from threading import RLock

import numpy as np

from .request_context import checkpoint


OBJECT_NAMES = ("catalog_identity_revisions", "catalog_identity_insert", "catalog_identity_delete", "catalog_identity_update")
OBJECT_SQL = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE name IN (?,?,?,?) ORDER BY name"
EMPTY_IDS = np.empty(0, dtype=np.int64)
EMPTY_SIGNATURES = np.empty((0, 32), dtype=np.uint8)
EMPTY_IDS.flags.writeable = False
EMPTY_SIGNATURES.flags.writeable = False


@lru_cache(maxsize=1)
def expected_schema():
    script = Path(__file__).with_name("desktop_schema.sql").read_text()
    marker = "VALUES(5,strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
    fragment = script.split(marker, 1)[1].split("INSERT OR IGNORE INTO schema_migrations", 1)[0]
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE audio_files(id,library_id,path,size_bytes,modified_ns)")
        connection.executescript(fragment)
        return tuple(tuple(row) for row in connection.execute(OBJECT_SQL, OBJECT_NAMES))


def trusted_revision(connection):
    try:
        if connection.execute("SELECT 1 FROM temp.sqlite_schema WHERE name='audio_files' LIMIT 1").fetchone() is not None:
            return None
        observed = tuple(tuple(row) for row in connection.execute(OBJECT_SQL, OBJECT_NAMES))
        if observed != expected_schema():
            return None
        versions = connection.execute("SELECT version,applied_at FROM main.schema_migrations ORDER BY version LIMIT 9").fetchall()
        if len(versions) not in (6, 7, 8) or any(type(row[0]) is not int or row[0] != index + 1
                                     or not isinstance(row[1], str) or not row[1].strip() for index, row in enumerate(versions)):
            return None
        columns = {row[1]: (row[2].upper(), row[3], row[5]) for row in connection.execute("PRAGMA main.table_info(audio_files)")}
        required = {"id": ("INTEGER", 0, 1), "library_id": ("TEXT", 1, 0), "path": ("TEXT", 1, 0),
                    "size_bytes": ("INTEGER", 1, 0), "modified_ns": ("INTEGER", 1, 0)}
        if any(columns.get(name) != definition for name, definition in required.items()):
            return None
        rows = connection.execute("SELECT id,revision FROM main.catalog_identity_revisions LIMIT 2").fetchall()
        if len(rows) == 1 and rows[0][0] == 1 and type(rows[0][1]) is bytes and len(rows[0][1]) == 16:
            return rows[0][1], connection.execute("PRAGMA main.schema_version").fetchone()[0]
    except sqlite3.Error:
        return None
    return None


class IdentityCache:
    """Bounded identities, optionally restored once per trusted revision.

    Requests below restore_min_rows IDs do not trigger disk reads; a larger request can
    replace their tiny memory cache. Disk growth writes require a successful
    memory publication and double the last attempted row count. Storage errors
    are best effort; retry waits for growth or a new revision. Explicit clear
    disables persistence for this instance permanently. No second disk-array
    cache is retained. Disk loads and payload packing occur outside this lock.
    """

    def __init__(self, max_rows=2_000_000, max_bytes=80 * 1024 * 1024, *, restart=None, restore_min_rows=4096):
        if type(max_rows) is not int or type(max_bytes) is not int or max_rows < 0 or max_bytes < 0:
            raise ValueError("素材身份缓存容量无效")
        self.max_rows = min(max_rows, max_bytes // 40)
        if type(restore_min_rows) is not int or restore_min_rows < 1:
            raise ValueError('Invalid identity restore threshold')
        self.restore_min_rows = restore_min_rows
        self.lock = RLock()
        self._revision = None
        self._generation = 0
        self._ids = EMPTY_IDS
        self._signatures = EMPTY_SIGNATURES
        self._restart = restart
        self._restart_enabled = restart is not None
        self._restart_attempted = None
        self._restart_written = None
        self._restart_saving = None

    @property
    def retained_rows(self):
        with self.lock:
            return len(self._ids)

    @property
    def retained_bytes(self):
        with self.lock:
            return self._ids.nbytes + self._signatures.nbytes

    def clear(self):
        with self.lock:
            self._restart_enabled = False
            self._generation += 1
            self._revision = None
            self._ids = EMPTY_IDS
            self._signatures = EMPTY_SIGNATURES

    def capture(self, connection, file_ids):
        from .search_tree import capture_signatures

        checkpoint()
        if not connection.in_transaction:
            raise ValueError("素材身份缓存必须在同一读取事务中使用")
        requested = np.fromiter((int(file_id) for file_id in file_ids), dtype=np.int64)
        if not len(requested):
            return b""
        revision = trusted_revision(connection)
        if revision is None:
            self.clear()
            return capture_signatures(connection, requested)
        with self.lock:
            generation = self._generation
            previous_revision = self._revision
            previous_ids = self._ids
            if revision == previous_revision:
                cached_ids, cached_signatures = self._ids, self._signatures
            else:
                cached_ids, cached_signatures = EMPTY_IDS, EMPTY_SIGNATURES
            restore = (self._restart_enabled and len(requested) >= self.restore_min_rows
                       and self.max_rows >= self.restore_min_rows and self._restart_attempted != revision)
            if restore:
                self._restart_attempted = revision
        if restore:
            restored = self._restart.load(connection, revision)
            checkpoint()
            with self.lock:
                checkpoint()
                if (restored is not None and len(restored[0]) <= self.max_rows and self._restart_enabled
                        and self._generation == generation and self._revision == previous_revision
                        and self._ids is previous_ids):
                    self._generation += 1
                    self._revision = revision
                    self._ids, self._signatures = restored
                    self._restart_written = revision, len(self._ids)
                    generation, previous_revision, previous_ids = self._generation, revision, self._ids
                    cached_ids, cached_signatures = self._ids, self._signatures
        if len(requested) >= 4096:
            order = np.argsort(requested, kind='stable')
            checkpoint()
            positions = np.empty(len(requested), dtype=np.int64)
            positions[order] = np.searchsorted(cached_ids, requested[order])
        else:
            positions = np.searchsorted(cached_ids, requested)
        present = positions < len(cached_ids)
        present[present] = cached_ids[positions[present]] == requested[present]
        checkpoint()
        result = np.empty((len(requested), 32), dtype=np.uint8)
        result[present] = cached_signatures[positions[present]]
        missing = np.unique(requested[~present])
        if len(missing):
            raw = capture_signatures(connection, missing)
            added = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 32)
            result[~present] = added[np.searchsorted(missing, requested[~present])]
            checkpoint()
            retained = self._retain(revision, generation, previous_revision, previous_ids, cached_ids, cached_signatures, missing, added)
            if retained is not None:
                self._persist(connection, revision, *retained)
        checkpoint()
        return result.tobytes()

    def _retain(self, revision, generation, previous_revision, previous_ids, cached_ids, cached_signatures, missing, added):
        if len(missing) > self.max_rows:
            return
        if len(cached_ids) + len(missing) > self.max_rows:
            combined_ids, combined_signatures = missing.copy(), added.copy()
        else:
            order = np.argsort(np.concatenate((cached_ids, missing)))
            combined_ids = np.concatenate((cached_ids, missing))[order]
            combined_signatures = np.concatenate((cached_signatures, added))[order]
        combined_ids.flags.writeable = False
        combined_signatures.flags.writeable = False
        checkpoint()
        with self.lock:
            if self._generation == generation and self._revision == previous_revision and self._ids is previous_ids:
                checkpoint()
                self._generation += 1
                self._revision = revision
                self._ids, self._signatures = combined_ids, combined_signatures
                return self._generation, combined_ids, combined_signatures

    def _persist(self, connection, revision, generation, ids, signatures):
        with self.lock:
            previous_rows = self._restart_written[1] if self._restart_written is not None and self._restart_written[0] == revision else 0
            if (not self._restart_enabled or self._restart_saving is not None or len(ids) < 4096
                    or len(ids) < 2 * previous_rows or self._generation != generation
                    or self._revision != revision or self._ids is not ids):
                return
            owner = object()
            self._restart_saving = owner

        @contextmanager
        def publication_guard():
            with self.lock:
                checkpoint()
                allowed = (self._restart_enabled and self._generation == generation
                           and self._revision == revision and self._ids is ids)
                if allowed:
                    self._restart_written = revision, len(ids)
                yield allowed

        try:
            self._restart.save(connection, revision, ids, signatures, publication_guard=publication_guard)
        finally:
            with self.lock:
                if self._restart_saving is owner:
                    self._restart_saving = None

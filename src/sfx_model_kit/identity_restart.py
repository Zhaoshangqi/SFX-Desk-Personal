"""Best-effort revision-bound identity persistence; never owns retained arrays.

load(connection, revision) returns immutable int64 IDs and uint8 (N,32)
signatures, or None. save(connection, revision, ids, signatures) is best effort
and returns no durability receipt. Both require the same pinned main catalog
and a currently trusted (16-byte identity revision, integer schema version).
Cancellation propagates. Invalid scope, input, storage or integrity is a miss.
The payload is N little-endian 40-byte records; its version is in the binding.
"""

from contextlib import nullcontext
import os
from pathlib import Path
import sqlite3
import stat

import numpy as np

from . import request_context
from .request_context import checkpoint
from .restart_cache import RestartCache


POLICY = "identity-signatures-le-i64-u8x32-v1"
MAX_BYTES = 80 * 1024 * 1024
RECORD = np.dtype([("id", "<i8"), ("signature", "u1", (32,))])


class IdentityRestart:
    def __init__(self, database, path, max_rows=2_000_000, max_bytes=MAX_BYTES):
        if type(max_rows) is not int or type(max_bytes) is not int or min(max_rows, max_bytes) < 0:
            raise ValueError("Invalid identity restart capacity")
        self.database = Path(database).resolve()
        self.path = Path(os.path.abspath(path))
        if self.path.resolve() == self.database:
            raise ValueError("Identity restart cache cannot overwrite its catalog")
        self.max_bytes = min(max_bytes, MAX_BYTES)
        self.max_rows = min(max_rows, self.max_bytes // RECORD.itemsize)
        self._cache = RestartCache(self.path, max_bytes=self.max_rows * RECORD.itemsize, max_entries=1)
        try:
            self._identity = self._database_identity()
        except OSError:
            self._identity = None

    def _database_identity(self):
        observed = self.database.stat()
        if not stat.S_ISREG(observed.st_mode) or not observed.st_ino:
            return None
        return observed.st_dev, observed.st_ino

    def _safe_path(self):
        if self.path.resolve() != self.path:
            return False
        for path in (self.path, *(Path(str(self.path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
            if path.is_symlink():
                return False
            if path.exists():
                observed = path.stat()
                if not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1:
                    return False
                if (observed.st_dev, observed.st_ino) == self._identity:
                    return False
        return True

    def _binding(self, connection, revision):
        from .search_identity import trusted_revision

        checkpoint()
        if (not self.max_rows or self._identity is None or not connection.in_transaction
                or type(revision) is not tuple or len(revision) != 2
                or type(revision[0]) is not bytes or len(revision[0]) != 16
                or type(revision[1]) is not int or revision[1] < 0):
            return None
        main = next((row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main"), None)
        if (not main or Path(main).resolve() != self.database or not self._safe_path()
                or self._database_identity() != self._identity or trusted_revision(connection) != revision
                or self._database_identity() != self._identity):
            return None
        return [POLICY, os.path.normcase(str(self.database)), *self._identity, revision[0].hex(), revision[1]]

    def _valid_ids(self, ids):
        if not 0 < len(ids) <= self.max_rows:
            return False
        previous = 0
        for start in range(0, len(ids), 8192):
            checkpoint()
            batch = ids[start:start + 8192]
            if int(batch[0]) <= previous or np.any(batch[1:] <= batch[:-1]):
                return False
            previous = int(batch[-1])
        return True

    def load(self, connection, revision):
        """Return zero-copy immutable views of validated bytes, or a cache miss."""
        checkpoint()
        try:
            binding = self._binding(connection, revision)
            if binding is None:
                return None
            payload = self._cache.get(binding)
            checkpoint()
            if (type(payload) is not bytes or not payload or len(payload) % RECORD.itemsize
                    or len(payload) > self.max_rows * RECORD.itemsize):
                return None
            records = np.frombuffer(payload, dtype=RECORD)
            ids, signatures = records["id"], records["signature"]
            if not self._valid_ids(ids) or self._binding(connection, revision) != binding:
                return None
            checkpoint()
            return ids, signatures
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
            checkpoint()
            return None

    def save(self, connection, revision, ids, signatures, *, publication_guard=None):
        """Best-effort publication; optional context-manager factory guards ownership.

        The guard yields permission and holds the owner's publication lock only
        during the final write, not array packing. Lock order is owner then request
        context, matching IdentityCache publication. No durability receipt is given.
        """
        checkpoint()
        try:
            binding = self._binding(connection, revision)
            if (binding is None or not isinstance(ids, np.ndarray) or ids.dtype != np.dtype("int64")
                    or ids.ndim != 1 or not isinstance(signatures, np.ndarray)
                    or signatures.dtype != np.dtype("uint8") or signatures.shape != (len(ids), 32)
                    or not self._valid_ids(ids)):
                return
            records = np.empty(len(ids), dtype=RECORD)
            for start in range(0, len(ids), 8192):
                checkpoint()
                records["id"][start:start + 8192] = ids[start:start + 8192]
                records["signature"][start:start + 8192] = signatures[start:start + 8192]
            if not self._valid_ids(records["id"]):
                return
            payload = records.tobytes()
            del records
            context = request_context._current.get()
            with publication_guard() if publication_guard is not None else nullcontext(True) as allowed:
                with context.lock if context is not None else nullcontext():
                    checkpoint()
                    if allowed and self._binding(connection, revision) == binding:
                        self._cache.put(binding, payload)
                    checkpoint()
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
            checkpoint()

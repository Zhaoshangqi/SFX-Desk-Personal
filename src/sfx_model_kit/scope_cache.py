from pathlib import Path
from threading import Lock
import sys
import json

import numpy as np

from .catalog_search_revision import trusted_search_revision
from .request_context import checkpoint


class ScopeCache:
    def __init__(self, database, max_rows=500_000, max_bytes=64 * 1024 * 1024, *, restart=None):
        self.database = Path(database).resolve()
        observed = self.database.stat()
        self.identity = observed.st_dev, observed.st_ino
        self.max_rows, self.max_bytes = max_rows, max_bytes
        self.lock = Lock()
        self.entry = None
        self.epoch = 0
        self.restart = restart

    def clear(self):
        with self.lock:
            self.entry = None
            self.epoch += 1
            self.restart = None

    def _binding(self, connection):
        main = next((row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main'), None)
        try:
            observed = self.database.stat()
            if not main or Path(main).resolve() != self.database or (observed.st_dev, observed.st_ino) != self.identity:
                return None
        except OSError:
            return None
        return trusted_search_revision(connection)

    def select(self, connection, base, where, params, *, cacheable=True):
        checkpoint()
        if not connection.in_transaction:
            raise ValueError('Scope caching requires a pinned catalog')
        binding = self._binding(connection) if cacheable else None
        key = (binding, base, where, tuple(params)) if binding is not None else None
        with self.lock:
            epoch = self.epoch
            entry = self.entry
            restart = self.restart
        if key is not None and entry is not None and entry[0] == key:
            checkpoint()
            return set(entry[1])
        selected = None
        restart_key = None
        if key is not None and restart is not None and self.max_rows > 0 and self.max_bytes > 0:
            try:
                restart_key = ['scope-selection-v1', str(self.database), *self.identity,
                               binding[0].hex(), binding[1], base, where, tuple(params)]
                json.dumps(restart_key, allow_nan=False)
            except (TypeError, ValueError):
                restart_key = None
            if restart_key is not None:
                payload = restart.get(restart_key)
                if type(payload) is bytes and len(payload) % 8 == 0 and len(payload) // 8 <= self.max_rows:
                    ids = np.frombuffer(payload, dtype='<i8')
                    if (not len(ids) or (ids[0] > 0 and np.all(ids[1:] > ids[:-1]))) and self._binding(connection) == binding:
                        with self.lock:
                            if epoch == self.epoch:
                                selected = set(ids.tolist())
        restored = selected is not None
        if selected is None:
            selected = set()
            cursor = connection.execute('SELECT a.id' + base + ' WHERE ' + where, params)
            try:
                while True:
                    checkpoint()
                    rows = cursor.fetchmany(4096)
                    if not rows:
                        break
                    selected.update(row[0] for row in rows)
            finally:
                cursor.close()
        checkpoint()
        if key is not None and len(selected) <= self.max_rows:
            frozen = frozenset(selected)
            if sys.getsizeof(frozen) + len(frozen) * 64 <= self.max_bytes:
                with self.lock:
                    checkpoint()
                    if epoch == self.epoch:
                        self.entry = key, frozen
                        if restart_key is not None and not restored:
                            restart.put(restart_key, np.asarray(sorted(frozen), dtype='<i8').tobytes())
        return selected

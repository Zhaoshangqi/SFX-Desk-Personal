from contextlib import closing
from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import threading

from .request_context import checkpoint


def file_identity(path):
    path = Path(path)
    try:
        info = path.stat()
        return [str(path.resolve()), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    except FileNotFoundError:
        return [str(path.resolve()), None]


class RestartCache:
    def __init__(self, path, max_bytes=64 * 1024 * 1024, max_entries=8, *, write_queue=None):
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.write_queue = write_queue
        self._memory = OrderedDict()
        self._memory_bytes = 0
        self._memory_lock = threading.Lock()

    def _key(self, binding):
        return hashlib.sha256(json.dumps(binding, sort_keys=True, separators=(',', ':')).encode('utf8')).hexdigest()

    def get(self, binding):
        checkpoint()
        if self.write_queue is not None:
            key = (str(self.path), self._key(binding))
            with self._memory_lock:
                payload = self._memory.get(key)
                if payload is not None:
                    return payload
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=.1)) as connection:
                row = connection.execute('SELECT payload,digest FROM entries WHERE key=? AND length(payload)<=?',
                                         (self._key(binding), self.max_bytes)).fetchone()
            checkpoint()
            if row is not None and type(row[0]) is bytes and hashlib.sha256(row[0]).hexdigest() == row[1]:
                return row[0]
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
        return None

    def put(self, binding, payload):
        checkpoint()
        if type(payload) is not bytes or len(payload) > self.max_bytes:
            return
        if self.write_queue is not None:
            captured = json.loads(json.dumps(binding))
            key = (str(self.path), self._key(captured))
            with self._memory_lock:
                self._memory_bytes -= len(self._memory.pop(key, b''))
                self._memory[key] = payload
                self._memory_bytes += len(payload)
                while self._memory and (len(self._memory) > min(32, self.max_entries) or self._memory_bytes > self.max_bytes):
                    self._memory_bytes -= len(self._memory.popitem(last=False)[1])
            destination = RestartCache(self.path, self.max_bytes, self.max_entries)
            self.write_queue.submit(lambda: destination._put(captured, payload), len(payload))
            return
        self._put(binding, payload)

    def _put(self, binding, payload):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=.1)) as connection, connection:
                connection.execute('PRAGMA synchronous=OFF')
                connection.execute('CREATE TABLE IF NOT EXISTS entries(key TEXT PRIMARY KEY,payload BLOB NOT NULL,digest TEXT NOT NULL,updated INTEGER NOT NULL)')
                connection.execute('BEGIN IMMEDIATE')
                connection.execute('INSERT OR REPLACE INTO entries VALUES(?,?,?,?)',
                                   (self._key(binding), payload, hashlib.sha256(payload).hexdigest(), time.time_ns()))
                rows = connection.execute('SELECT key,length(payload) FROM entries ORDER BY updated DESC,key').fetchall()
                total = 0
                for position, (key, size) in enumerate(rows):
                    total += size
                    if position >= self.max_entries or total > self.max_bytes:
                        connection.execute('DELETE FROM entries WHERE key=?', (key,))
                checkpoint()
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass

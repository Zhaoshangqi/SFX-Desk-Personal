import json
from pathlib import Path
import sys
import struct
from threading import Lock
import zlib

from .catalog_search_revision import trusted_search_revision
from .request_context import checkpoint as request_checkpoint
from .restart_cache import RestartCache


FIELDS = ('id', 'library_id', 'path', 'file_name', 'extension', 'parent_path', 'size_bytes',
          'available', 'duration_ms', 'sample_rate', 'channels', 'description', 'ucs_catid',
          'ucs_category', 'ucs_subcategory', 'ucs_confidence', 'vendor', 'collection')
PROJECTION = ('SELECT a.id,a.library_id,a.path,a.file_name,a.extension,a.parent_path,a.size_bytes,a.available,'
              'd.duration_ms,d.sample_rate,d.channels,d.description,d.ucs_catid,d.ucs_category,'
              'd.ucs_subcategory,d.ucs_confidence,d.vendor,d.collection '
              'FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id')
HEADER = struct.Struct('<8sQ')
ROW_HEADER = struct.Struct('<qI')
MAX_ROW_BYTES = 4 * 1024 * 1024


class MaterialRecordCache:
    def __init__(self, database, *, max_bytes=256 * 1024 * 1024, max_rows=500_000, restart_path=None):
        self.database = Path(database).resolve()
        observed = self.database.stat()
        self.identity = observed.st_dev, observed.st_ino
        self.max_bytes, self.max_rows = max_bytes, max_rows
        self._lock = Lock()
        self._entry = None
        self._epoch = 0
        self._closed = False
        self.retained_bytes = 0
        self.retained_rows = 0
        self.restart = RestartCache(restart_path, max_bytes=max_bytes, max_entries=1) if restart_path else None

    def _restart_key(self, binding):
        return ['material-records-v1', str(self.database), *self.identity, binding[0].hex(), binding[1]]

    def _restore(self, binding, checkpoint):
        if self.restart is None:
            return None
        payload = self.restart.get(self._restart_key(binding))
        if payload is None or len(payload) < HEADER.size:
            return None
        magic, count = HEADER.unpack_from(payload)
        if magic != b'SFXROWS1' or count > self.max_rows:
            return None
        records = {}
        retained, offset, previous = 0, HEADER.size, 0
        for position in range(count):
            if position % 128 == 0:
                checkpoint()
            if offset + ROW_HEADER.size > len(payload):
                return None
            identifier, size = ROW_HEADER.unpack_from(payload, offset)
            offset += ROW_HEADER.size
            if identifier <= previous or not 0 < size <= MAX_ROW_BYTES + 65536 or offset + size > len(payload):
                return None
            compressed = payload[offset:offset + size]
            records[identifier] = compressed
            retained += sys.getsizeof(identifier) + sys.getsizeof(compressed)
            if retained + sys.getsizeof(records) > self.max_bytes:
                return None
            offset += size
            previous = identifier
        return (records, retained) if offset == len(payload) else None

    def _persist(self, binding, records, checkpoint):
        if self.restart is None:
            return
        payload = bytearray(HEADER.pack(b'SFXROWS1', len(records)))
        for position, (identifier, compressed) in enumerate(records.items()):
            if position % 128 == 0:
                checkpoint()
            payload.extend(ROW_HEADER.pack(identifier, len(compressed)))
            payload.extend(compressed)
        checkpoint()
        self.restart.put(self._restart_key(binding), bytes(payload))

    def _binding(self, connection):
        if not connection.in_transaction:
            return None
        main = next((row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main'), None)
        try:
            observed = self.database.stat()
            if not main or Path(main).resolve() != self.database or (observed.st_dev, observed.st_ino) != self.identity:
                return None
        except OSError:
            return None
        return trusted_search_revision(connection)

    def clear(self):
        with self._lock:
            self._entry = None
            self._epoch += 1
            self.retained_bytes = self.retained_rows = 0

    def close(self):
        with self._lock:
            self._closed = True
            self._entry = None
            self._epoch += 1
            self.retained_bytes = self.retained_rows = 0

    def prepare(self, connection, *, checkpoint=request_checkpoint, restore_only=False):
        checkpoint()
        binding = self._binding(connection)
        with self._lock:
            if self._closed or binding is None or self.max_rows <= 0 or self.max_bytes <= 0:
                return False
            if self._entry is not None and self._entry[0] == binding:
                return True
            self._entry = None
            self.retained_bytes = self.retained_rows = 0
            epoch = self._epoch
        restored = self._restore(binding, checkpoint)
        if restored is not None:
            records, retained = restored
            return self._publish(connection, binding, records, retained, epoch, checkpoint)
        if restore_only:
            return False
        records = {}
        retained = 0
        cursor = connection.execute(PROJECTION + ' ORDER BY a.id LIMIT ?', (self.max_rows + 1,))
        try:
            while rows := cursor.fetchmany(128):
                checkpoint()
                for row in rows:
                    if len(records) >= self.max_rows:
                        return False
                    encoded = json.dumps(tuple(row), ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf8')
                    if len(encoded) > MAX_ROW_BYTES:
                        return False
                    payload = zlib.compress(encoded, level=1)
                    records[row[0]] = payload
                    retained += sys.getsizeof(row[0]) + sys.getsizeof(payload)
                    if retained + sys.getsizeof(records) > self.max_bytes:
                        return False
        finally:
            cursor.close()
        published = self._publish(connection, binding, records, retained, epoch, checkpoint)
        if published:
            self._persist(binding, records, checkpoint)
        return published

    def _publish(self, connection, binding, records, retained, epoch, checkpoint):
        checkpoint()
        if retained + sys.getsizeof(records) > self.max_bytes or len(records) > self.max_rows:
            return False
        if self._binding(connection) != binding:
            return False
        with self._lock:
            if self._closed or epoch != self._epoch:
                return False
            self._entry = binding, records
            self.retained_bytes = retained + sys.getsizeof(records)
            self.retained_rows = len(records)
        return True

    def get(self, connection, file_ids):
        request_checkpoint()
        with self._lock:
            if self._closed or self._entry is None:
                return None
        binding = self._binding(connection)
        with self._lock:
            entry = self._entry
            if self._closed or binding is None or entry is None or entry[0] != binding:
                return None
            payloads = {identifier: entry[1].get(identifier) for identifier in file_ids}
        if any(payload is None for payload in payloads.values()):
            return None
        records = {}
        for identifier, payload in payloads.items():
            request_checkpoint()
            try:
                decoder = zlib.decompressobj()
                raw = decoder.decompress(payload, MAX_ROW_BYTES + 1)
                if len(raw) > MAX_ROW_BYTES or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                    raise ValueError('Invalid compressed list row')
                values = json.loads(raw)
                if not isinstance(values, list) or len(values) != len(FIELDS) or type(values[0]) is not int or values[0] != identifier:
                    raise ValueError('Invalid list row fields')
                records[identifier] = dict(zip(FIELDS, values))
            except (ValueError, UnicodeError, zlib.error):
                self.clear()
                return None
        return records

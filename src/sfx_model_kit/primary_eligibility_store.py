from contextlib import closing, contextmanager, nullcontext
import hashlib
from .local_data_path import local_data_path
import json
import os
from pathlib import Path
import sqlite3
import stat
import struct
import tempfile

from . import request_context
from .catalog_search_revision import trusted_search_revision
from .keyword_projection_cache import trusted_schema
from .request_context import checkpoint


POLICY = "primary-eligible-json-v1"
MAGIC = b"SFXPE01\0"
PREFIX = struct.Struct("<8sI")
RECORD = struct.Struct("<q16sB")
MAX_HEADER = 4096
MAX_DISK_BYTES = 8 * 1024 * 1024


def catalog_binding(database, proof, token):
    if proof is None or token is None:
        return None
    try:
        identity = database.stat()
        if not identity.st_ino or not stat.S_ISREG(identity.st_mode):
            return None
        return {"policy": POLICY, "database": os.path.normcase(str(database)),
                "fileIdentity": [identity.st_dev, identity.st_ino], "schemaProof": list(proof),
                "searchRevision": [token[0].hex(), token[1]]}
    except OSError:
        return None


def _stamp(path):
    try:
        observed = path.lstat()
        return observed.st_dev, observed.st_ino, observed.st_size, observed.st_mtime_ns
    except FileNotFoundError:
        return None


@contextmanager
def _publication_lock(path):
    with path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class PrimaryEligibilityStore:
    def __init__(self, database, max_rows, max_bytes):
        self.database = Path(database)
        self.directory = self.database.parent / "cache"
        name = hashlib.sha256(self.database.name.encode("utf-8")).hexdigest()[:16]
        self.path = self.directory / f"primary-eligibility-{name}-v1.bin"
        self.lock_path = self.path.with_suffix(".lock")
        self.max_rows = max_rows
        self.limit = min(MAX_DISK_BYTES, max_bytes, MAX_HEADER + PREFIX.size + 32 + RECORD.size * max_rows)

    def _safe(self):
        if not self.max_rows or not self.limit or not local_data_path(self.database):
            return False
        if self.directory.resolve() != self.directory:
            return False
        for path in (self.path, self.lock_path):
            if path.is_symlink():
                return False
            if path.exists():
                observed = path.stat()
                if not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1:
                    return False
        return True

    def load(self, binding):
        checkpoint()
        observed = None
        try:
            if binding is None or not self._safe():
                return None, observed
            observed = _stamp(self.path)
            if observed is None or observed[2] > self.limit:
                return None, observed
            with self.path.open("rb") as stream:
                contents = stream.read(self.limit + 1)
            checkpoint()
            if len(contents) > self.limit or len(contents) < PREFIX.size + 32 or _stamp(self.path) != observed:
                return None, observed
            body, checksum = contents[:-32], contents[-32:]
            if hashlib.sha256(body).digest() != checksum:
                return None, observed
            magic, length = PREFIX.unpack_from(body)
            if magic != MAGIC or length > MAX_HEADER or PREFIX.size + length > len(body):
                return None, observed
            if json.loads(body[PREFIX.size:PREFIX.size + length]) != binding:
                return None, observed
            payload = body[PREFIX.size + length:]
            if len(payload) % RECORD.size or len(payload) // RECORD.size > self.max_rows:
                return None, observed
            previous = 0
            for position, (file_id, revision, eligible) in enumerate(RECORD.iter_unpack(payload)):
                if position % 500 == 0:
                    checkpoint()
                if file_id <= previous or eligible not in (0, 1):
                    return None, observed
                previous = file_id
            return payload, observed
        except (OSError, ValueError, TypeError, RecursionError, struct.error):
            return None, observed

    def _encode(self, binding, entries):
        header = json.dumps(binding, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(header) > MAX_HEADER:
            return None
        capacity = min(self.max_rows, max(0, (self.limit - PREFIX.size - len(header) - 32) // RECORD.size))
        if not capacity:
            return None
        contents = bytearray(PREFIX.pack(MAGIC, len(header)))
        contents.extend(header)
        for position, file_id in enumerate(sorted(entries)):
            if position >= capacity:
                break
            if position % 500 == 0:
                checkpoint()
            entry = entries[file_id]
            contents.extend(RECORD.pack(file_id, entry.revision, entry.eligible))
        contents.extend(hashlib.sha256(contents).digest())
        return contents

    def _current_binding(self):
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=0)) as reader:
            reader.execute("BEGIN")
            proof = trusted_schema(reader)
            token = trusted_search_revision(reader) if proof is not None else None
            return catalog_binding(self.database, proof, token)

    def publish(self, binding, entries, observed, owns_publication, *, commit_publication=None):
        temporary = None
        try:
            if binding is None or not entries or not self._safe():
                return False, observed
            contents = self._encode(binding, entries)
            checkpoint()
            if contents is None or not owns_publication():
                return False, observed
            self.directory.mkdir(exist_ok=True)
            if not self._safe():
                return False, observed
            with _publication_lock(self.lock_path) as acquired:
                if not acquired or _stamp(self.path) != observed or self._current_binding() != binding:
                    return False, observed
                with tempfile.NamedTemporaryFile(dir=self.directory, prefix=self.path.name + ".", suffix=".tmp", delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(contents)
                    stream.flush()
                    os.fsync(stream.fileno())
                def replace():
                    nonlocal temporary
                    context = request_context._current.get()
                    with context.lock if context is not None else nullcontext():
                        checkpoint()
                        if not owns_publication() or not self._safe() or _stamp(self.path) != observed:
                            return False, observed
                        os.replace(temporary, self.path)
                        temporary = None
                        return True, _stamp(self.path)

                return replace() if commit_publication is None else commit_publication(replace)
        except (OSError, sqlite3.Error, ValueError, TypeError, struct.error):
            return False, observed
        finally:
            if temporary is not None:
                try:
                    temporary.unlink()
                except OSError:
                    pass

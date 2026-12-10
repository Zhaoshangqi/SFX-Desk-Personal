from contextlib import contextmanager
from array import array
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
import json
import hashlib
from pathlib import Path
import re
import sys
from threading import Lock, RLock

import numpy as np

from .keyword_projection_cache import trusted_schema
from .request_context import checkpoint
from .catalog_search_revision import trusted_search_revision
from .primary_eligibility_store import PrimaryEligibilityStore, RECORD, catalog_binding
from .restart_cache import RestartCache


MAX_ROWS = 200_000
MAX_BYTES = 64 * 1024 * 1024
# Only false or a JSON number can decode to a secondary flag. The common literal 1
# is safe to skip, but 1e-9999 (for example) can decode to zero.
_POSSIBLE_SECONDARY = re.compile(r'"is_primary"\s*:\s*(?:false|[-02-9]|1(?!\s*[,}]))')


def primary_eligible(raw):
    if isinstance(raw, str) and r"\u" not in raw and not _POSSIBLE_SECONDARY.search(raw):
        return True
    try:
        metadata = json.loads(raw) if raw else {}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return True
    value = metadata.get("is_primary") if isinstance(metadata, dict) else None
    return not (value is False or type(value) in (int, float) and value == 0)


def _covered_selection(packed, previous):
    _, covered, selected = previous
    eligible = np.frombuffer(selected, dtype=np.uint64)
    if packed == covered:
        return set(eligible.tolist())
    if len(packed) >= len(covered):
        return None
    requested = np.frombuffer(packed, dtype=np.uint64)
    if not len(requested):
        return set()
    coverage = np.frombuffer(covered, dtype=np.uint64)
    positions = np.searchsorted(coverage, requested)
    if positions[-1] >= len(coverage) or not np.array_equal(coverage[positions], requested):
        return None
    indices = np.searchsorted(eligible, requested)
    valid = indices < len(eligible)
    candidates = requested[valid]
    return set(candidates[eligible[indices[valid]] == candidates].tolist())


@dataclass(frozen=True, slots=True)
class _Entry:
    revision: bytes
    eligible: bool
    charge: int


_ENTRY_FIXED_BYTES = sum(sys.getsizeof(value) for value in (bytes(16), True, 0, _Entry(bytes(16), True, 0)))


@lru_cache(maxsize=16)
def _reservation(max_rows, max_bytes):
    minimum = _ENTRY_FIXED_BYTES + sys.getsizeof(1)
    rows = min(max_rows, max_bytes // minimum)
    return rows, sys.getsizeof(dict.fromkeys(range(rows)))


@dataclass(slots=True)
class EligibilityScope:
    owner: object
    connection: object
    epoch: int
    trusted: bool
    active: bool = True


class PrimaryEligibilityCache:
    def __init__(self, database, max_rows=MAX_ROWS, max_bytes=MAX_BYTES, selection_max_rows=None, persist_selection=False):
        if type(max_rows) is not int or type(max_bytes) is not int or max_rows < 0 or max_bytes < 0:
            raise ValueError("Primary eligibility cache capacity is invalid")
        self.database = Path(database).resolve()
        self.max_rows = min(max_rows, MAX_ROWS)
        self.max_bytes = min(max_bytes, MAX_BYTES)
        if selection_max_rows is not None and (type(selection_max_rows) is not int or selection_max_rows < 0):
            raise ValueError("Primary selection capacity is invalid")
        self.selection_max_rows = min(selection_max_rows, 3_000_000) if selection_max_rows is not None else self.max_rows
        self._admission_rows, self._container_bytes = _reservation(self.max_rows, self.max_bytes)
        self._entries = {}
        self._payload_bytes = 0
        self._lock = RLock()
        self._wide_read = Lock()
        self._owner = object()
        self._proof = None
        self._epoch = 0
        self._closed = False
        self._statistics = {"hits": 0, "metadataRows": 0, "revisionRows": 0, "fullCatalogScans": 0}
        self._selection = None
        self._selection_bytes = 0
        self._disk = PrimaryEligibilityStore(self.database, self.max_rows, self.max_bytes)
        self._disk_attempted = False
        self._disk_stamp = None
        self._disk_saved = None
        self._entry_version = 0
        self._publication_owner = None
        self._restart = RestartCache(self.database.parent / 'cache/primary-selections-v1.sqlite3') if persist_selection else None

    @property
    def retained_rows(self):
        with self._lock:
            return len(self._entries)

    @property
    def retained_bytes(self):
        with self._lock:
            return (self._payload_bytes + sys.getsizeof(self._entries) if self._entries else 0) + self._selection_bytes

    @property
    def statistics(self):
        with self._lock:
            return dict(self._statistics)

    def _clear(self):
        self._entries = {}
        self._payload_bytes = 0
        self._epoch += 1
        self._selection = None
        self._selection_bytes = 0
        self._publication_owner = None
        self._entry_version += 1

    def clear(self):
        with self._lock:
            self._disk_attempted = True
            self._clear()
            self._proof = None

    def close(self):
        with self._lock:
            self._disk_attempted = True
            self._closed = True
            self._clear()
            self._proof = None

    @contextmanager
    def scope(self, connection):
        checkpoint()
        if not connection.in_transaction:
            raise ValueError("Primary eligibility requires a pinned catalog transaction")
        main = next((row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main"), None)
        if not main or Path(main).resolve() != self.database:
            raise ValueError("Primary eligibility cannot cross catalogs")
        proof = trusted_schema(connection)
        checkpoint()
        with self._lock:
            if self._closed:
                proof = None
            if proof != self._proof:
                self._clear()
                self._proof = proof
            scope = EligibilityScope(self._owner, connection, self._epoch, proof is not None)
        try:
            yield scope
        finally:
            scope.active = False

    def eligible_ids(self, connection, scope, file_ids, *, full_browse=False):
        checkpoint()
        if (not isinstance(scope, EligibilityScope) or scope.owner is not self._owner or scope.connection is not connection
                or not scope.active or not connection.in_transaction):
            raise ValueError("Primary eligibility scope is expired or belongs to another transaction")
        requested_ids = tuple(file_ids)
        if any(type(file_id) is not int or file_id <= 0 for file_id in requested_ids):
            raise ValueError("Primary eligibility requires positive integer file IDs")
        requested = frozenset(requested_ids)
        token = trusted_search_revision(connection) if scope.trusted else None
        packed_requested = array("Q", sorted(requested)).tobytes() if token is not None and len(requested) <= self.selection_max_rows else None
        with self._lock:
            previous = self._selection if (packed_requested is not None and not self._closed and scope.epoch == self._epoch
                                           and self._selection is not None and self._selection[0] == token) else None
        if previous is not None:
            selected = _covered_selection(packed_requested, previous)
            checkpoint()
            with self._lock:
                if selected is not None and not self._closed and scope.epoch == self._epoch:
                    return selected
        restart_binding = None
        if self._restart is not None and packed_requested is not None and not self._closed and scope.epoch == self._epoch:
            binding = catalog_binding(self.database, self._proof, token)
            if binding is not None:
                restart_binding = [binding, hashlib.sha256(packed_requested).hexdigest()]
                saved = self._restart.get(restart_binding)
                if saved is not None and len(saved) % 8 == 0 and len(saved) <= len(packed_requested):
                    restored = array('Q')
                    restored.frombytes(saved)
                    selected = set(restored)
                    if len(selected) == len(restored) and selected <= requested:
                        self._retain_selection(scope, token, packed_requested, saved)
                        return selected
        if full_browse and packed_requested is not None and len(requested) > self.max_rows:
            # Concurrent sidebar and home reads can share only an identical pinned selection.
            while not self._wide_read.acquire(timeout=.05):
                checkpoint()
            try:
                checkpoint()
                with self._lock:
                    previous = self._selection
                    if (scope.epoch == self._epoch and previous is not None
                            and previous[0] == token and previous[1] == packed_requested):
                        return set(np.frombuffer(previous[2], dtype=np.uint64).tolist())
                selected = self._read_wide(connection, requested)
                retained = array("Q", sorted(selected)).tobytes()
                self._retain_selection(scope, token, packed_requested, retained)
            finally:
                self._wide_read.release()
            if restart_binding is not None:
                self._restart.put(restart_binding, retained)
            return selected
        with self._lock:
            publication = object()
            self._publication_owner = publication
            binding = catalog_binding(self.database, self._proof, token) if scope.epoch == self._epoch else None
            if binding is not None and not self._closed and not self._disk_attempted:
                self._disk_attempted = True
                payload, observed = self._disk.load(binding)
                current = (not self._closed and scope.epoch == self._epoch
                           and self._publication_owner is publication)
                if current:
                    self._disk_stamp = observed
                if payload is not None and current:
                    for position, (file_id, revision, flag) in enumerate(RECORD.iter_unpack(payload)):
                        if position % 500 == 0:
                            checkpoint()
                        charge = _ENTRY_FIXED_BYTES + sys.getsizeof(file_id)
                        if (len(self._entries) >= self._admission_rows
                                or self._payload_bytes + charge + self._container_bytes + self._selection_bytes > self.max_bytes):
                            break
                        self._entries[file_id] = _Entry(revision, bool(flag), charge)
                        self._payload_bytes += charge
                        self._entry_version += 1
                    self._disk_saved = (token, self._entry_version)
            if self._selection is not None and self._selection[0] != token:
                self._selection = None
                self._selection_bytes = 0
        selected = set()
        identifiers = iter(requested)
        while batch := list(islice(identifiers, 500)):
            checkpoint()
            if any(type(file_id) is not int or file_id <= 0 for file_id in batch):
                raise ValueError("Primary eligibility requires positive integer file IDs")
            selected.update(self._batch(connection, scope, batch))
        checkpoint()
        if restart_binding is not None:
            self._restart.put(restart_binding, array('Q', sorted(selected)).tobytes())
        if token is not None and packed_requested is not None:
            retained = array("Q", sorted(selected)).tobytes()
            self._retain_selection(scope, token, packed_requested, retained)
        def owns_publication():
            with self._lock:
                return (not self._closed and scope.epoch == self._epoch
                        and self._publication_owner is publication)

        with self._lock:
            if binding is None or not owns_publication() or self._disk_saved == (token, self._entry_version):
                return selected
            entries = self._entries.copy()
            saved_version = (token, self._entry_version)
            observed = self._disk_stamp

        def commit_publication(action):
            with self._lock:
                if not owns_publication():
                    return False, observed
                published, stamp = action()
                if published:
                    self._disk_stamp = stamp
                    self._disk_saved = saved_version
                return published, stamp

        self._disk.publish(binding, entries, observed, owns_publication, commit_publication=commit_publication)
        return selected

    def _read_wide(self, connection, requested):
        # IDs already exist in this transaction. Missing metadata is eligible by default.
        selected = set(requested)
        cursor = connection.execute(
            """SELECT file_id, CASE WHEN typeof(metadata_json) != 'text'
                   OR instr(metadata_json, '"is_primary"') OR instr(metadata_json, ?)
                   THEN metadata_json END FROM main.audio_details""", (r"\u",))
        parsed = 0
        try:
            while rows := cursor.fetchmany(256):
                checkpoint()
                for file_id, raw in rows:
                    if raw is not None and file_id in selected:
                        parsed += 1
                        if not primary_eligible(raw):
                            selected.remove(file_id)
        finally:
            cursor.close()
        checkpoint()
        with self._lock:
            self._statistics["fullCatalogScans"] += 1
            self._statistics["metadataRows"] += parsed
        return selected

    def _retain_selection(self, scope, token, requested, selected):
        charge = (sys.getsizeof((token, requested, selected)) + sys.getsizeof(token)
                  + sum(sys.getsizeof(value) for value in token) + sys.getsizeof(requested) + sys.getsizeof(selected))
        with self._lock:
            if (not self._closed and scope.epoch == self._epoch
                    and self._payload_bytes + sys.getsizeof(self._entries) + charge <= self.max_bytes):
                if self._selection is not None and self._selection[0] == token and len(self._selection[1]) > len(requested):
                    return
                self._selection = (token, requested, selected)
                self._selection_bytes = charge

    def _batch(self, connection, scope, file_ids):
        placeholders = ",".join("?" for _ in file_ids)
        revision = "revisions.revision" if scope.trusted else "NULL"
        join = " LEFT JOIN main.catalog_keyword_revisions revisions ON revisions.file_id=files.id" if scope.trusted else ""
        records = connection.execute("SELECT files.id," + revision + " FROM main.audio_files files" + join
                                     + " WHERE files.id IN (" + placeholders + ")", file_ids).fetchall()
        checkpoint()
        selected, missing = set(), {}
        with self._lock:
            self._statistics["revisionRows"] += len(records)
            for file_id, revision in records:
                checkpoint()
                usable = not self._closed and scope.trusted and scope.epoch == self._epoch and type(revision) is bytes and len(revision) == 16
                entry = self._entries.get(file_id)
                if usable and entry is not None and entry.revision == revision:
                    if entry.eligible:
                        selected.add(file_id)
                    self._statistics["hits"] += 1
                else:
                    missing[file_id] = (revision if usable else None, entry)
        if not missing:
            return selected
        checkpoint()
        placeholders = ",".join("?" for _ in missing)
        records = connection.execute(
            "SELECT files.id,details.metadata_json FROM main.audio_files files LEFT JOIN main.audio_details details ON details.file_id=files.id"
            + " WHERE files.id IN (" + placeholders + ")", list(missing)).fetchall()
        checkpoint()
        if len(records) != len(missing):
            raise ValueError("Primary eligibility catalog membership changed during the read")
        with self._lock:
            self._statistics["metadataRows"] += len(records)
        pending = []
        for file_id, raw in records:
            checkpoint()
            eligible = primary_eligible(raw)
            if eligible:
                selected.add(file_id)
            revision, previous = missing[file_id]
            if revision is not None:
                charge = _ENTRY_FIXED_BYTES + sys.getsizeof(file_id)
                pending.append((file_id, previous, _Entry(revision, eligible, charge)))
        checkpoint()
        with self._lock:
            checkpoint()
            if not self._closed and scope.epoch == self._epoch:
                for file_id, previous, entry in pending:
                    current = self._entries.get(file_id)
                    if current is not previous:
                        continue
                    payload = self._payload_bytes - (current.charge if current is not None else 0) + entry.charge
                    if (current is None and len(self._entries) >= self._admission_rows) or payload + self._container_bytes + self._selection_bytes > self.max_bytes:
                        continue
                    self._entries[file_id] = entry
                    self._payload_bytes = payload
                    self._entry_version += 1
        return selected

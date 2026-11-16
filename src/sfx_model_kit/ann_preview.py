"""Optional, uncertified ANN previews; complete search remains authoritative.

Construction and refresh never start work. start starts one coalescing worker;
refresh only wakes that worker. search requires a pinned main-catalog connection
and returns exact float32 CLAP scores for at most 4096 approximate candidates,
or None on unavailable/stale/busy state. Scope filtering can return fewer rows.
The requested limit bounds candidate work as well as output. If retained exact
delta rows plus one candidate per indexed generation exceed it, search misses.
No totals, sessions, persistence receipts or quality certification are produced.
The current conservative delta allowance is at most 512 rows total, reserving
half the default 1024-candidate budget for indexed generations. Larger/new excess deltas
are indexed before publication. At most 64 generations and 2M physical rows are
accepted. Old artifacts are retained; this manager does not delete cache files.
New builds require an 8GiB background cache quota reservation, conservatively
estimating two vector payloads plus 1KiB graph/key overhead per indexed row.
Existing over-quota artifacts can reopen. A cross-process exclusive build marker
serializes reservations; a crash-left marker safely prevents new builds until
an operator removes it. Native index memory is not part of VectorSearchCache LRU.

The catalog's SPACE/dimension binds the embedding contract, not model files:
the caller must supply embeddings from its independently verified runtime.
Full hashes and native build/open run only in the background. Artifact integrity
between opens uses stat validation, not protection against hostile timestamp
restoration. Original matrices must follow the immutable generation protocol.
"""

from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import sqlite3
import threading
import time

import numpy as np

from .candidate_index import CandidateIndex, CandidateUnavailable, GenerationIdentity, Limits
from .candidate_index import _stamp as _artifact_stamp
from . import candidate_index
from .catalog_search_revision import trusted_search_revision
from .desktop_store import DIMENSION, SPACE
from .request_context import checkpoint
from .vector_search import GenerationMapping, VectorSearchCache


MAX_CANDIDATES = 4096
DEFAULT_PREVIEW_BUDGET = 1024
RETRY_SECONDS = 30.0
MAX_DELTA_ROWS = 4096
MAX_GENERATIONS = 64
MAX_ROWS = 2_000_000
MAX_ARTIFACT_BYTES = 8 * 1024 ** 3
_TABLES = ('vector_generations', 'vector_rows', 'vector_mapping_revisions', 'catalog_count_revisions')
_NAMES = ','.join('?' for name in _TABLES)
_OBJECTS = f"name COLLATE NOCASE IN ({_NAMES}) OR (type='trigger' AND tbl_name COLLATE NOCASE IN ({_NAMES}))"
_SCHEMA = f'SELECT type,name,tbl_name,sql FROM main.sqlite_schema WHERE {_OBJECTS} ORDER BY name'


@lru_cache(maxsize=1)
def _canonical_schema():
    with closing(sqlite3.connect(':memory:')) as connection:
        for filename in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
            connection.executescript(Path(__file__).with_name(filename).read_text())
        return tuple(connection.execute(_SCHEMA, _TABLES * 2))


def _file_stamp(path):
    path = Path(path).resolve(strict=True)
    observed = path.stat()
    return str(path), observed.st_dev, observed.st_ino, observed.st_size, observed.st_mtime_ns, observed.st_ctime_ns


@dataclass(frozen=True)
class _Entry:
    descriptor: tuple
    mapping: object
    matrix: np.ndarray
    index: CandidateIndex | None


class AnnPreview:
    """Single-worker immutable publication; close is terminal and timeout bounded."""

    def __init__(self, database, data_root, priority):
        self.database = Path(database).resolve()
        self.path = Path(data_root).resolve() / 'cache' / 'ann-preview-v1'
        self.priority = priority
        self._database_id = None
        self._lock = threading.Lock()
        self._search_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._view = None
        self._state = 'idle'
        self._reason = None
        self._build_seconds = 0.0
        self._retry_after = 0.0
        self._cache = VectorSearchCache()

    def start(self):
        with self._lock:
            if self._stop.is_set():
                return
            if self._thread is None:
                self._wake.set()
                self._thread = threading.Thread(target=self._worker, name='ann-preview', daemon=True)
                self._thread.start()

    def refresh(self):
        with self._lock:
            if (self._thread is not None and not self._stop.is_set()
                    and time.monotonic() >= self._retry_after):
                self._wake.set()

    def status(self):
        with self._lock:
            view = self._view
            return dict(state=self._state, reason=self._reason, provisional=True,
                        qualityCertified=False, candidateLimit=MAX_CANDIDATES,
                        generations=len(view[1]) if view else 0,
                        buildSeconds=self._build_seconds)

    def _cancel(self):
        if self._stop.is_set():
            raise CandidateUnavailable('closed')

    def _background_checkpoint(self):
        self._cancel()
        self.priority.wait(self._cancel)

    def _catalog(self, connection):
        if not connection.in_transaction:
            raise CandidateUnavailable('unpinned_catalog')
        main = next((row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main'), None)
        observed = self.database.stat()
        identity = observed.st_dev, observed.st_ino
        if not main or Path(main).resolve() != self.database or identity != self._database_id:
            raise CandidateUnavailable('database_changed')
        revision = trusted_search_revision(connection)
        if revision is None:
            raise CandidateUnavailable('untrusted_catalog')
        if (connection.execute(f'SELECT 1 FROM temp.sqlite_schema WHERE {_OBJECTS} LIMIT 1', _TABLES * 2).fetchone()
                or tuple(tuple(row) for row in connection.execute(_SCHEMA, _TABLES * 2)) != _canonical_schema()):
            raise CandidateUnavailable('untrusted_vector_schema')
        tokens = tuple(tuple(row) for row in connection.execute(
            'SELECT id,files_revision,vectors_revision FROM main.catalog_count_revisions LIMIT 2'))
        if (len(tokens) != 1 or tokens[0][0] != 1
                or any(type(token) is not bytes or len(token) != 16 for token in tokens[0][1:])):
            raise CandidateUnavailable('untrusted_vector_revision')
        cursor = connection.execute('SELECT g.*, COALESCE(r.revision,0) AS mapping_revision '
                                    'FROM main.vector_generations g LEFT JOIN main.vector_mapping_revisions r '
                                    "ON r.generation_id=g.id WHERE g.state='active' ORDER BY g.id LIMIT ?",
                                    (MAX_GENERATIONS + 1,))
        names = [column[0] for column in cursor.description]
        generations = [dict(zip(names, row)) for row in cursor]
        if len(generations) > MAX_GENERATIONS:
            raise CandidateUnavailable('generation_limit')
        descriptors = []
        total = 0
        for generation in generations:
            if generation['embedding_space_id'] != SPACE or generation['dimension'] != DIMENSION:
                raise CandidateUnavailable('model_binding')
            count = generation['row_count']
            stamp = _file_stamp(generation['matrix_path'])
            if type(count) is not int or count <= 0 or stamp[3] != count * DIMENSION * 4:
                raise CandidateUnavailable('matrix_size')
            total += count
            descriptors.append((tuple(sorted(generation.items())), stamp))
        if total > MAX_ROWS:
            raise CandidateUnavailable('row_limit')
        return (identity, revision, tokens, tuple(descriptors)), generations

    def _read_catalog(self):
        connection = sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True, timeout=.1)
        connection.execute('BEGIN')
        return connection

    def _artifact_usage(self):
        total = 0
        pending = [self.path]
        while pending:
            self._background_checkpoint()
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    self._background_checkpoint()
                    if entry.is_symlink():
                        raise CandidateUnavailable('unsafe_artifact_path')
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                    else:
                        raise CandidateUnavailable('unsafe_artifact_path')
                    if total > MAX_ARTIFACT_BYTES:
                        return total
        return total

    def _load_mapping(self, connection, generation, descriptor):
        generation_id = generation['id']
        cached = self._cache.mappings.get(generation_id)
        if cached is not None and cached.identity == descriptor:
            self._cache.mappings.move_to_end(generation_id)
            return cached, self._cache.matrices[generation_id]
        self._cache._discard(generation_id)
        row_count = generation['row_count']
        if type(row_count) is not int or not 0 < row_count <= MAX_ROWS:
            raise CandidateUnavailable('row_limit')
        self._background_checkpoint()
        positions = np.empty(row_count, dtype=np.int64)
        identifiers = np.empty(row_count, dtype=np.int64)
        seen = set()
        count, previous = 0, -1
        with closing(connection.execute(
                'SELECT row_index,file_id FROM main.vector_rows WHERE generation_id=? ORDER BY row_index',
                (generation_id,))) as cursor:
            while True:
                self._background_checkpoint()
                rows = cursor.fetchmany(4096)
                self._background_checkpoint()
                if not rows:
                    break
                pairs = np.asarray([tuple(row) for row in rows], dtype=np.int64).reshape(-1, 2)
                batch_positions, batch_ids = pairs[:, 0], pairs[:, 1]
                batch_set = set(batch_ids.tolist())
                if (count + len(rows) > row_count or int(batch_positions[0]) <= previous
                        or np.any(np.diff(batch_positions) <= 0) or np.any(batch_positions >= row_count)
                        or np.any(batch_ids <= 0) or len(batch_set) != len(rows) or seen.intersection(batch_set)):
                    raise CandidateUnavailable('invalid_mapping')
                seen.update(batch_set)
                positions[count:count + len(rows)] = batch_positions
                identifiers[count:count + len(rows)] = batch_ids
                count += len(rows)
                previous = int(batch_positions[-1])
                self._background_checkpoint()
        del seen
        positions.resize(count, refcheck=False)
        identifiers.resize(count, refcheck=False)
        positions.flags.writeable = identifiers.flags.writeable = False
        mapping = GenerationMapping(descriptor, positions, identifiers)
        matrix_cost = row_count * DIMENSION * 4
        if matrix_cost <= 1024 * 1024:
            matrix = np.fromfile(generation['matrix_path'], dtype='<f4').reshape(row_count, DIMENSION)
            matrix.flags.writeable = False
        else:
            matrix = np.memmap(generation['matrix_path'], dtype='<f4', mode='r', shape=(row_count, DIMENSION))
            matrix_cost = 0
        self._background_checkpoint()
        if (self._cache.max_generations > 0 and mapping.nbytes <= self._cache.max_mapping_bytes
                and matrix_cost <= self._cache.max_matrix_bytes):
            while self._cache.mappings and (len(self._cache.mappings) >= self._cache.max_generations
                    or self._cache.cached_mapping_bytes + mapping.nbytes > self._cache.max_mapping_bytes
                    or self._cache.cached_matrix_bytes + matrix_cost > self._cache.max_matrix_bytes):
                self._cache._discard(next(iter(self._cache.mappings)))
            self._cache.mappings[generation_id] = mapping
            self._cache.matrices[generation_id] = matrix
            self._cache.matrix_costs[generation_id] = matrix_cost
            self._cache.cached_mapping_bytes += mapping.nbytes
            self._cache.cached_matrix_bytes += matrix_cost
        return mapping, matrix

    def _open_or_build(self, path, identity, matrix, positions):
        options = dict(limits=Limits(batch_rows=1024), checkpoint=self._background_checkpoint)
        if path.exists():
            return CandidateIndex.open(path, identity, matrix, **options)
        if self.path.resolve() != self.path:
            raise CandidateUnavailable('unsafe_artifact_path')
        self.path.mkdir(parents=True, exist_ok=True)
        marker = self.path / '.build-lock'
        try:
            descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as error:
            raise CandidateUnavailable('artifact_build_busy') from error
        try:
            self._background_checkpoint()
            if path.exists():
                return CandidateIndex.open(path, identity, matrix, **options)
            estimate = 2 * matrix.nbytes + len(positions) * 1024 + 1024 * 1024
            if self._artifact_usage() > MAX_ARTIFACT_BYTES - estimate:
                raise CandidateUnavailable('artifact_quota')
            index = CandidateIndex.build(path, identity, matrix, positions, **options)
            if self._artifact_usage() > MAX_ARTIFACT_BYTES:
                raise CandidateUnavailable('artifact_quota')
            return index
        finally:
            os.close(descriptor)
            marker.unlink()

    def _prepare(self):
        self._background_checkpoint()
        factory = candidate_index._usearch_factory()
        candidate_index._backend_version(factory)
        self._background_checkpoint()
        observed = self.database.stat()
        identity = observed.st_dev, observed.st_ino
        if self._database_id is None:
            self._database_id = identity
        with closing(self._read_catalog()) as connection:
            binding, generations = self._catalog(connection)
            with self._lock:
                previous = self._view
            if previous is not None:
                for entry in previous[1]:
                    if entry.index is not None and _artifact_stamp(entry.index.path) != entry.index._stamp:
                        raise CandidateUnavailable('artifact_changed')
            if previous is not None and previous[0] == binding:
                return previous
            loaded = []
            for descriptor, generation in zip(binding[3], generations):
                self._background_checkpoint()
                mapping, matrix = self._load_mapping(connection, generation, descriptor)
                loaded.append((descriptor, mapping, matrix, generation))
        entries = []
        delta_rows = 0
        old_entries = {entry.descriptor: entry for entry in previous[1]} if previous else {}
        for descriptor, mapping, matrix, generation in loaded:
            self._background_checkpoint()
            count = len(mapping.positions)
            if count <= MAX_DELTA_ROWS and delta_rows + count <= min(MAX_DELTA_ROWS, DEFAULT_PREVIEW_BUDGET // 2):
                delta_rows += count
                entries.append(_Entry(descriptor, mapping, matrix, None))
                continue
            old = old_entries.get(descriptor)
            if old is not None and old.index is not None:
                entries.append(old)
                continue
            hasher = hashlib.sha256()
            for values in (mapping.positions, mapping.file_ids):
                for start in range(0, len(values), 4096):
                    self._background_checkpoint()
                    hasher.update(values[start:start + 4096].tobytes())
            digest = hasher.hexdigest()
            identity = GenerationIdentity.from_vectors(SPACE, generation['id'], matrix, checkpoint=self._background_checkpoint)
            key = hashlib.sha256(repr((str(self.database), self._database_id, descriptor, digest, identity)).encode()).hexdigest()
            path = self.path / key
            index = self._open_or_build(path, identity, matrix, mapping.positions)
            if not np.array_equal(index._rows, mapping.positions):
                raise CandidateUnavailable('mapping_mismatch')
            entries.append(_Entry(descriptor, mapping, matrix, index))
        with closing(self._read_catalog()) as connection:
            if self._catalog(connection)[0] != binding:
                self._wake.set()
                raise CandidateUnavailable('catalog_changed')
        self._background_checkpoint()
        return binding, tuple(entries)

    def _worker(self):
        try:
            while not self._stop.is_set():
                self._wake.wait()
                self._wake.clear()
                if self._stop.is_set():
                    break
                started = time.monotonic()
                with self._lock:
                    if started < self._retry_after:
                        continue
                    self._state = 'building'
                try:
                    view = self._prepare()
                    with self._lock:
                        if not self._stop.is_set():
                            self._view = view
                            self._state, self._reason = 'ready', None
                            self._retry_after = 0.0
                            self._build_seconds = time.monotonic() - started
                except Exception as error:
                    with self._lock:
                        if not self._stop.is_set():
                            self._view = None
                            self._state, self._reason = 'unavailable', str(error)
                            if str(error) != 'catalog_changed':
                                self._retry_after = time.monotonic() + RETRY_SECONDS
                                self._wake.clear()
        finally:
            self._cache.clear()

    def search(self, connection, embedding, allowed, limit=DEFAULT_PREVIEW_BUDGET):
        checkpoint()
        if type(limit) is not int or not 1 <= limit <= MAX_CANDIDATES:
            return None
        if not self._search_lock.acquire(blocking=False):
            return None
        try:
            with self._lock:
                view = self._view
            if self._stop.is_set() or view is None:
                return None
            if self._catalog(connection)[0] != view[0]:
                self.refresh()
                return None
            query = np.asarray(embedding)
            if query.dtype != np.float32 or query.shape != (DIMENSION,) or not np.isfinite(query).all():
                return None
            entries = view[1]
            delta = sum(len(entry.mapping.positions) for entry in entries if entry.index is None)
            indexed = sum(entry.index is not None for entry in entries)
            budget = limit - delta
            if budget < indexed or budget < 0:
                return None
            scores = {}
            for entry in entries:
                checkpoint()
                self._cancel()
                if entry.index is None:
                    positions = entry.mapping.positions
                    values = entry.matrix[positions] @ query
                    identifiers = entry.mapping.file_ids
                else:
                    count = budget // indexed
                    budget -= count
                    indexed -= 1
                    result = entry.index.preview(query, candidate_count=count, limit=count, checkpoint=checkpoint)
                    if not result.available:
                        return None
                    positions = np.asarray(result.row_indices, dtype=np.int64)
                    identifiers = entry.mapping.file_ids[np.searchsorted(entry.mapping.positions, positions)]
                    values = result.scores
                for identifier, score in zip(identifiers, values):
                    identifier, score = int(identifier), float(score)
                    if not np.isfinite(score):
                        return None
                    if identifier in allowed:
                        scores[identifier] = max(scores.get(identifier, -float('inf')), score)
            checkpoint()
            self._cancel()
            if self._catalog(connection)[0] != view[0]:
                self.refresh()
                return None
            return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]
        except (CandidateUnavailable, OSError, sqlite3.Error, ValueError, TypeError, IndexError):
            checkpoint()
            return None
        finally:
            self._search_lock.release()

    def close(self, timeout_seconds=5.0):
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        self._stop.set()
        self._wake.set()
        with self._lock:
            self._state = 'closed'
            self._view = None
            thread = self._thread
        if thread is not None:
            thread.join(max(0.0, deadline - time.monotonic()))
        acquired = self._search_lock.acquire(timeout=max(0.0, deadline - time.monotonic()))
        if acquired:
            self._search_lock.release()
            if thread is None or not thread.is_alive():
                self._cache.clear()
        return acquired and (thread is None or not thread.is_alive())

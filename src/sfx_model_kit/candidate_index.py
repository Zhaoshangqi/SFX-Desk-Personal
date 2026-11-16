"""Standalone, opt-in USearch candidate experiment; no production search hooks.

Scores are original float32 inner products (supply unit vectors for cosine).
Generation IDs must name immutable snapshots, including row-to-file mappings.
Read-only arrays/memmaps must stay immutable for the lifetime of an open handle;
writable input matrices are copied. Keys are original matrix row indices, not
file IDs. Callers own mapping, filtering, fallback and full-result counting.

Build/open raise CandidateUnavailable for unusable artifacts or optional backend.
Search returns an explicit unavailable result, never a silent empty success or
an implicit exact scan. A checkpoint is a zero-argument callback that may raise;
its exceptions propagate. Native add/search/save/load calls cannot be interrupted
mid-call. Instances are single-owner, not concurrently mutable.

Quality schema 2 rejects old mean-only reports. An externally approved
RepresentativeBinding must match the model/generation, query bytes, named query
set and exact eligible row scope at measurement AND search. This is a local
approval contract, not a signed attestation or proof of representativeness.
Never create an approval automatically from a successful benchmark.

Integration contract: build/open a sealed artifact; measure_quality(...,
requested_depth=2000, candidate_count=3000, representative=True,
representative_binding=approved_binding); then search(..., enabled=True,
limit=2000, candidate_count=3000, representative_binding=approved_binding).
Pass identical eligible_rows and delta_rows to both operations if not using the
full generation. Catch CandidateUnavailable on build/open and route unavailable
SearchResult to the existing exact fallback. Do not derive approval from the
stored report. Only explicitly measured depths (100 and requested_depth) qualify.

eligible_rows defaults to the FULL immutable generation, not merely indexed rows.
Exact ground truth includes uncovered eligible rows and reports coverage gaps;
any gap blocks use, even with perfect measured recall. Filtered scopes need a
dedicated index whose keys are within that scope, approved evidence for that
scope, and complete base+delta coverage. Postfiltering a broader ANN pool, changed
filters, thresholds, cross-generation merges and row-to-file deduplication are
NOT qualified by this gate. Full result totals remain unknown. Delta rows are
exact-scored original float32 rows and are bound to the measured coverage.
"""

from dataclasses import asdict, dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import tempfile

import numpy as np


class CandidateUnavailable(RuntimeError):
    """The caller must use its existing exact fallback; reason is machine-readable."""


def _noop():
    pass


def _integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise ValueError(f'{name} must be an integer >= {minimum}')
    return int(value)


def _matrix(vectors):
    if not isinstance(vectors, np.ndarray) or vectors.ndim != 2 or vectors.dtype != np.float32:
        raise ValueError('vectors must be a two-dimensional float32 array')
    if min(vectors.shape) < 1:
        raise ValueError('vectors must be nonempty')
    return vectors


def _vector_digest(vectors, batch_rows=4096, checkpoint=_noop):
    _matrix(vectors)
    digest = sha256()
    for start in range(0, len(vectors), batch_rows):
        checkpoint()
        batch = vectors[start:start + batch_rows]
        if not np.isfinite(batch).all():
            raise ValueError('vectors must be finite')
        digest.update(np.ascontiguousarray(batch, dtype='<f4').tobytes())
    checkpoint()
    return digest.hexdigest()


@dataclass(frozen=True)
class GenerationIdentity:
    model_id: str
    generation_id: str
    row_count: int
    dimension: int
    vectors_sha256: str

    def __post_init__(self):
        if not isinstance(self.model_id, str) or not self.model_id.strip():
            raise ValueError('model_id is required')
        if not isinstance(self.generation_id, str) or not self.generation_id.strip():
            raise ValueError('generation_id is required')
        _integer(self.row_count, 'row_count', 1)
        _integer(self.dimension, 'dimension', 1)
        if not isinstance(self.vectors_sha256, str) or len(self.vectors_sha256) != 64:
            raise ValueError('vectors_sha256 is required')
        if any(character not in '0123456789abcdef' for character in self.vectors_sha256):
            raise ValueError('invalid vectors_sha256')

    @classmethod
    def from_vectors(cls, model_id, generation_id, vectors, *, checkpoint=_noop):
        digest = _vector_digest(vectors, checkpoint=checkpoint)
        return cls(model_id, generation_id, len(vectors), vectors.shape[1], digest)


@dataclass(frozen=True)
class Limits:
    batch_rows: int = 4096
    max_candidates: int = 4096
    max_delta_rows: int = 4096
    max_pending_rows: int = 4096
    max_quality_queries: int = 4096

    def __post_init__(self):
        for name, value in asdict(self).items():
            _integer(value, name, 1 if name in ('batch_rows', 'max_candidates', 'max_quality_queries') else 0)


def _sha256_text(value):
    return (isinstance(value, str) and len(value) == 64
            and all(character in '0123456789abcdef' for character in value))


@dataclass(frozen=True)
class RepresentativeBinding:
    """Owner-approved workload binding; tests may use explicit fixture-only IDs.

    approval_id identifies an external review; scope_id names its retrieval
    workload. Hashes bind the actual data, not filenames or a boolean label.
    Callers must keep the approval source independent of quality.json.
    """

    identity: GenerationIdentity
    query_set_id: str
    queries_sha256: str
    eligible_rows_sha256: str
    scope_id: str
    approval_id: str

    def __post_init__(self):
        if not isinstance(self.identity, GenerationIdentity):
            raise ValueError('binding requires GenerationIdentity')
        for value in (self.query_set_id, self.scope_id, self.approval_id):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('binding names and approval_id must be nonempty')
        if not all(_sha256_text(value) for value in (self.queries_sha256, self.eligible_rows_sha256)):
            raise ValueError('binding hashes must be lowercase SHA256')

    @classmethod
    def from_dict(cls, value):
        try:
            fields = dict(value)
            fields['identity'] = GenerationIdentity(**fields['identity'])
            return cls(**fields)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError('invalid representative binding') from error


def query_set_sha256(queries, *, checkpoint=_noop):
    """Compute bytes binding without making any representative claim."""
    return _vector_digest(queries, checkpoint=checkpoint)


def row_scope_sha256(row_indices, row_count):
    """Hash canonical original row keys, independent of input order."""
    return _rows_digest(_rows(row_indices, row_count))


def _rows_digest(rows):
    return sha256(np.ascontiguousarray(rows, dtype='<i8').tobytes()).hexdigest()


@dataclass(frozen=True)
class SearchResult:
    available: bool
    reason: str
    row_indices: tuple = ()
    scores: tuple = ()
    candidate_count: int = 0
    full_total: None = None


def _usearch_factory():
    try:
        from usearch.index import Index
    except (ImportError, OSError) as error:
        raise CandidateUnavailable('backend_unavailable') from error
    return Index


def _backend_call(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except Exception as error:
        raise CandidateUnavailable('backend_error') from error


def _backend_version(factory):
    if factory.__module__.split('.')[0] != 'usearch':
        return 'injected-test-backend'
    try:
        return version('usearch')
    except PackageNotFoundError as error:
        raise CandidateUnavailable('backend_version_unavailable') from error


def _artifact_write(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except OSError as error:
        raise CandidateUnavailable('artifact_write_failed') from error


def _file_digest(path, checkpoint):
    digest = sha256()
    try:
        stream = open(path, 'rb')
    except OSError as error:
        raise CandidateUnavailable('artifact_missing') from error
    with stream:
        while True:
            checkpoint()
            try:
                chunk = stream.read(1024 * 1024)
            except OSError as error:
                raise CandidateUnavailable('artifact_unreadable') from error
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)


def _read_json(path, max_bytes=65536):
    try:
        if path.stat().st_size > max_bytes:
            raise ValueError('oversized metadata')
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('metadata must be an object')
        return value
    except (OSError, ValueError, UnicodeError) as error:
        raise CandidateUnavailable('metadata_unavailable') from error


def _write_json(path, value):
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(prefix='.metadata-', dir=path.parent)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError as error:
        raise CandidateUnavailable('artifact_write_failed') from error
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)


def _rows(value, row_count):
    rows = np.asarray(value)
    if rows.ndim != 1 or (rows.size and rows.dtype.kind not in 'iu'):
        raise ValueError('row indices must be a one-dimensional integer array')
    if rows.size and (np.any(rows < 0) or np.any(rows >= row_count)):
        raise ValueError('row index out of range')
    rows = np.sort(rows.astype(np.int64, copy=True))
    if np.any(rows[1:] == rows[:-1]):
        raise ValueError('duplicate row index')
    rows.flags.writeable = False
    return rows


def _stamp(path):
    try:
        return tuple((stat.st_size, stat.st_mtime_ns, stat.st_ino)
                     for stat in ((path / name).stat()
                                  for name in ('manifest.json', 'index.usearch', 'rows.npy')))
    except OSError as error:
        raise CandidateUnavailable('artifact_missing') from error


def _metrics(depth, eligible_count, hits, returned):
    effective = min(depth, eligible_count)
    if effective < 1 or not hits or len(hits) != len(returned):
        raise ValueError('invalid quality sample count')
    for hit_count, result_count in zip(hits, returned):
        if (type(hit_count) is not int or type(result_count) is not int
                or not 0 <= hit_count <= result_count <= effective):
            raise ValueError('invalid quality counts')
    recalls = np.asarray(hits, dtype=np.float64) / effective
    coverage = np.asarray(returned, dtype=np.float64) / effective
    return dict(effective_depth=effective, hits=hits, returned=returned,
                mean_recall=float(np.mean(recalls)), min_recall=float(np.min(recalls)),
                mean_result_coverage=float(np.mean(coverage)), min_result_coverage=float(np.min(coverage)))


class CandidateIndex:
    """Persist a sealed HNSW snapshot; explicitly measure before opting in."""

    def __init__(self, path, identity, vectors, rows, backend, manifest, limits):
        self.path = Path(path)
        self.identity = identity
        self.limits = limits
        self._vectors = vectors.copy() if vectors.flags.writeable else vectors.view()
        self._vectors.flags.writeable = False
        self._rows = rows
        self._backend = backend
        self._manifest = manifest
        self._stamp = _stamp(self.path)

    @staticmethod
    def _verify_vectors(identity, vectors, limits, checkpoint):
        _matrix(vectors)
        if vectors.shape != (identity.row_count, identity.dimension):
            raise CandidateUnavailable('generation_mismatch')
        if _vector_digest(vectors, limits.batch_rows, checkpoint) != identity.vectors_sha256:
            raise CandidateUnavailable('generation_mismatch')

    @classmethod
    def build(cls, path, identity, vectors, row_indices, *, limits=Limits(),
              backend_factory=None, checkpoint=_noop):
        """Create a NEW directory only. Publication is a final directory rename."""
        path = Path(path)
        if path.exists():
            raise CandidateUnavailable('destination_exists')
        cls._verify_vectors(identity, vectors, limits, checkpoint)
        rows = _rows(row_indices, identity.row_count)
        if not len(rows):
            raise ValueError('at least one indexed row is required')
        factory = backend_factory if backend_factory is not None else _usearch_factory()
        config = dict(ndim=identity.dimension, metric='ip', dtype='f32',
                      connectivity=32, expansion_add=128, expansion_search=128)
        backend = _backend_call(factory, **config)
        for start in range(0, len(rows), limits.batch_rows):
            checkpoint()
            batch = rows[start:start + limits.batch_rows]
            _backend_call(backend.add, batch, np.ascontiguousarray(vectors[batch]), threads=1)
        checkpoint()
        temporary = None
        try:
            _artifact_write(path.parent.mkdir, parents=True, exist_ok=True)
            temporary = Path(_artifact_write(tempfile.mkdtemp, prefix='.candidate-', dir=path.parent))
            _backend_call(backend.save, str(temporary / 'index.usearch'))
            checkpoint()
            _artifact_write(np.save, temporary / 'rows.npy', rows, allow_pickle=False)
            manifest = dict(schema=1, identity=asdict(identity), config=config, threads=1,
                            backend=f'{factory.__module__}.{factory.__qualname__}',
                            backend_version=_backend_version(factory),
                            indexed_rows=len(rows),
                            index_sha256=_file_digest(temporary / 'index.usearch', checkpoint),
                            rows_sha256=_file_digest(temporary / 'rows.npy', checkpoint))
            _write_json(temporary / 'manifest.json', manifest)
            checkpoint()
            if path.exists():
                raise CandidateUnavailable('destination_exists')
            _artifact_write(temporary.rename, path)
            temporary = None
        finally:
            if temporary is not None:
                shutil.rmtree(temporary)
        return cls(path, identity, vectors, rows, backend, manifest, limits)

    @classmethod
    def open(cls, path, identity, vectors, *, limits=Limits(), backend_factory=None,
             checkpoint=_noop):
        path = Path(path)
        before = _stamp(path)
        manifest = _read_json(path / 'manifest.json')
        config = dict(ndim=identity.dimension, metric='ip', dtype='f32',
                      connectivity=32, expansion_add=128, expansion_search=128)
        if manifest.get('schema') != 1 or manifest.get('identity') != asdict(identity):
            raise CandidateUnavailable('generation_mismatch')
        if manifest.get('config') != config or manifest.get('threads') != 1:
            raise CandidateUnavailable('config_mismatch')
        cls._verify_vectors(identity, vectors, limits, checkpoint)
        for filename, field in (('index.usearch', 'index_sha256'), ('rows.npy', 'rows_sha256')):
            if _file_digest(path / filename, checkpoint) != manifest.get(field):
                raise CandidateUnavailable('artifact_corrupt')
        try:
            stored_rows = np.load(path / 'rows.npy', allow_pickle=False)
            rows = _rows(stored_rows, identity.row_count)
            if not len(rows) or not np.array_equal(rows, stored_rows):
                raise ValueError('invalid stored rows')
        except (OSError, ValueError) as error:
            raise CandidateUnavailable('artifact_corrupt') from error
        if len(rows) != manifest.get('indexed_rows'):
            raise CandidateUnavailable('artifact_corrupt')
        factory = backend_factory if backend_factory is not None else _usearch_factory()
        if (manifest.get('backend') != f'{factory.__module__}.{factory.__qualname__}'
                or manifest.get('backend_version') != _backend_version(factory)):
            raise CandidateUnavailable('backend_mismatch')
        checkpoint()
        backend = _backend_call(factory, **config)
        _backend_call(backend.load, str(path / 'index.usearch'))
        checkpoint()
        if _backend_call(len, backend) != len(rows) or _stamp(path) != before:
            raise CandidateUnavailable('artifact_changed')
        return cls(path, identity, vectors, rows, backend, manifest, limits)

    def _query(self, query):
        query = np.asarray(query)
        if query.dtype != np.float32 or query.shape != (self.identity.dimension,):
            raise ValueError('query must be a float32 vector with matching dimension')
        if not np.isfinite(query).all():
            raise ValueError('query must be finite')
        return np.ascontiguousarray(query)

    def _budget(self, count):
        count = _integer(count, 'candidate_count', 1)
        if count > self.limits.max_candidates:
            raise CandidateUnavailable('candidate_limit')
        return count

    def _candidates(self, query, count, checkpoint):
        checkpoint()
        matches = _backend_call(self._backend.search, query, min(count, len(self._rows)), threads=1)
        checkpoint()
        try:
            raw = np.asarray(matches.keys)
            rows = _rows(raw, self.identity.row_count)
            positions = np.searchsorted(self._rows, rows)
            if (len(rows) > count or np.any(positions >= len(self._rows))
                    or not np.array_equal(self._rows[positions], rows)):
                raise ValueError('unexpected backend keys')
        except (AttributeError, TypeError, ValueError) as error:
            raise CandidateUnavailable('backend_invalid_keys') from error
        return rows

    def _exact(self, query, rows, limit, checkpoint):
        best_rows = np.empty(0, dtype=np.int64)
        best_scores = np.empty(0, dtype=np.float32)
        for start in range(0, len(rows), self.limits.batch_rows):
            checkpoint()
            batch = rows[start:start + self.limits.batch_rows]
            scores = self._vectors[batch] @ query
            if not np.isfinite(scores).all():
                raise CandidateUnavailable('invalid_scores')
            merged_rows = np.concatenate((best_rows, batch))
            merged_scores = np.concatenate((best_scores, scores))
            order = np.lexsort((merged_rows, -merged_scores))[:limit]
            best_rows, best_scores = merged_rows[order], merged_scores[order]
        checkpoint()
        return best_rows, best_scores

    def _evidence_scope(self):
        return dict(identity=asdict(self.identity), index_sha256=self._manifest['index_sha256'],
                    rows_sha256=self._manifest['rows_sha256'], config=self._manifest['config'],
                    backend=self._manifest['backend'], threads=self._manifest['threads'],
                    backend_version=self._manifest['backend_version'])

    def _coverage(self, eligible_rows, delta_rows):
        if len(delta_rows) > self.limits.max_delta_rows:
            raise CandidateUnavailable('delta_limit')
        delta = _rows(delta_rows, self.identity.row_count)
        eligible = (np.arange(self.identity.row_count, dtype=np.int64) if eligible_rows is None
                    else _rows(eligible_rows, self.identity.row_count))
        covered = np.union1d(self._rows, delta)
        if np.setdiff1d(covered, eligible, assume_unique=True).size:
            raise CandidateUnavailable('unsupported_filtered_scope')
        coverage = dict(eligible_rows=len(eligible), indexed_rows=len(self._rows),
                        delta_rows=len(delta), covered_rows=len(covered), missing_rows=len(eligible) - len(covered),
                        eligible_rows_sha256=_rows_digest(eligible), delta_rows_sha256=_rows_digest(delta))
        return eligible, delta, coverage

    def _binding_matches(self, binding, query_set_id, query_digest, coverage):
        return (isinstance(binding, RepresentativeBinding) and binding.identity == self.identity
                and binding.query_set_id == query_set_id and binding.queries_sha256 == query_digest
                and binding.eligible_rows_sha256 == coverage['eligible_rows_sha256'])

    def _quality_allows(self, candidate_count, limit, binding, coverage):
        try:
            report = _read_json(self.path / 'quality.json', max_bytes=2 * 1024 * 1024)
            depth = _integer(report.get('requested_depth'), 'requested_depth', 1)
            query_count = _integer(report.get('query_count'), 'query_count', 1)
            if not (report.get('schema') == 2 and report.get('k') == 100
                    and all(report.get(key) == value for key, value in self._evidence_scope().items())
                    and report.get('representative') is True and coverage['missing_rows'] == 0
                    and coverage['eligible_rows'] >= 100 and report.get('coverage') == coverage
                    and query_count <= self.limits.max_quality_queries
                    and type(report.get('candidate_count')) is int and report['candidate_count'] == candidate_count
                    and candidate_count >= max(100, depth) and limit in (100, depth)
                    and self._binding_matches(binding, report.get('query_set_id'), report.get('queries_sha256'), coverage)
                    and report.get('representative_binding') == asdict(binding)):
                return False
            for measured_depth in set((100, depth)):
                metric = report['metrics'][str(measured_depth)]
                if len(metric['hits']) != query_count or len(metric['returned']) != query_count:
                    return False
                computed = _metrics(measured_depth, coverage['eligible_rows'], metric['hits'], metric['returned'])
                if (metric != computed or computed['min_recall'] < .98
                        or computed['mean_recall'] < .98 or computed['min_result_coverage'] < 1.0):
                    return False
            return (type(report.get('recall_at_100')) in (int, float)
                    and report['recall_at_100'] == report['metrics']['100']['mean_recall']
                    and report.get('recall_at_requested_depth') == report['metrics'][str(depth)]['mean_recall'])
        except (CandidateUnavailable, ValueError, KeyError, TypeError):
            return False

    def preview(self, query, *, candidate_count=256, limit=200, checkpoint=_noop):
        """Uncertified temporary candidates only; never a complete search result."""
        try:
            query = self._query(query)
            count = self._budget(candidate_count)
            _integer(limit, 'limit', 1)
            if limit > count:
                return SearchResult(False, 'candidate_limit')
            if _stamp(self.path) != self._stamp:
                return SearchResult(False, 'artifact_changed')
            candidates = self._candidates(query, count, checkpoint)
            rows, scores = self._exact(query, candidates, limit, checkpoint)
            if _stamp(self.path) != self._stamp:
                return SearchResult(False, 'artifact_changed')
            return SearchResult(True, 'provisional_uncertified', tuple(rows.tolist()),
                                tuple(scores.tolist()), len(candidates))
        except CandidateUnavailable as error:
            return SearchResult(False, str(error))

    def search(self, query, *, enabled=False, candidate_count=256, limit=100,
               delta_rows=(), pending_count=0, eligible_rows=None,
               representative_binding=None, checkpoint=_noop):
        if enabled is not True:
            return SearchResult(False, 'disabled')
        query = self._query(query)
        _integer(limit, 'limit', 1)
        _integer(pending_count, 'pending_count')
        if pending_count > self.limits.max_pending_rows:
            return SearchResult(False, 'pending_limit')
        if pending_count:
            return SearchResult(False, 'pending_unindexed')
        if len(delta_rows) > self.limits.max_delta_rows:
            return SearchResult(False, 'delta_limit')
        try:
            self._budget(candidate_count)
            if limit > candidate_count:
                return SearchResult(False, 'unmeasured_limit')
            if _stamp(self.path) != self._stamp:
                return SearchResult(False, 'artifact_changed')
            checkpoint()
            eligible, delta, coverage = self._coverage(eligible_rows, delta_rows)
            if not self._quality_allows(candidate_count, limit, representative_binding, coverage):
                return SearchResult(False, 'quality_unavailable')
            candidates = self._candidates(query, candidate_count, checkpoint)
            merged = np.union1d(candidates, delta)
            if len(merged) < min(limit, len(eligible)):
                return SearchResult(False, 'insufficient_candidates')
            rows, scores = self._exact(query, merged, limit, checkpoint)
            return SearchResult(True, 'ok', tuple(rows.tolist()), tuple(scores.tolist()), len(merged))
        except CandidateUnavailable as error:
            return SearchResult(False, str(error))

    def measure_quality(self, queries, *, query_set_id, representative=False,
                        candidate_count=256, requested_depth=100, eligible_rows=None,
                        delta_rows=(), representative_binding=None, checkpoint=_noop):
        """Measure top100 AND requested depth against ALL eligible float32 rows.

        Per-query hit counts, effective depths and returned-result coverage are
        recorded. Complete row coverage and >=.98 recall on EVERY measured query
        at BOTH depths are necessary for use. A representative boolean alone is
        insufficient; schema1 reports are never upgraded. Evaluation bypasses
        search's gate for diagnostics only and does not enable ANN.
        """
        _matrix(queries)
        if queries.shape[1] != self.identity.dimension:
            raise ValueError('queries must have matching dimension')
        if len(queries) > self.limits.max_quality_queries:
            raise CandidateUnavailable('quality_query_limit')
        requested_depth = _integer(requested_depth, 'requested_depth', 1)
        if not isinstance(query_set_id, str) or not query_set_id.strip():
            raise ValueError('query_set_id is required')
        if type(representative) is not bool:
            raise ValueError('representative must be a boolean')
        self._budget(candidate_count)
        if candidate_count < max(100, requested_depth):
            raise ValueError('candidate_count must cover top100 and requested_depth')
        if _stamp(self.path) != self._stamp:
            raise CandidateUnavailable('artifact_changed')
        query_digest = _vector_digest(queries, self.limits.batch_rows, checkpoint)
        eligible, delta, coverage = self._coverage(eligible_rows, delta_rows)
        if len(eligible) < 100:
            raise ValueError('Recall@100 requires at least 100 eligible rows')
        if representative and not self._binding_matches(
                representative_binding, query_set_id, query_digest, coverage):
            raise ValueError('representative binding must match queries, generation and eligible scope')
        if not representative and representative_binding is not None:
            raise ValueError('representative binding requires explicit representative=True')
        counts = {depth: ([], []) for depth in set((100, requested_depth))}
        maximum_depth = max(counts)
        for query in queries:
            checkpoint()
            candidates = self._candidates(query, candidate_count, checkpoint)
            approximate, _ = self._exact(query, np.union1d(candidates, delta), maximum_depth, checkpoint)
            exact, _ = self._exact(query, eligible, maximum_depth, checkpoint)
            for depth, (hits, returned) in counts.items():
                hits.append(len(np.intersect1d(approximate[:depth], exact[:depth])))
                returned.append(len(approximate[:depth]))
        metrics = {str(depth): _metrics(depth, len(eligible), *values) for depth, values in counts.items()}
        report = dict(self._evidence_scope(), schema=2, k=100, query_set_id=query_set_id,
                      query_count=len(queries), queries_sha256=query_digest,
                      representative=representative, candidate_count=candidate_count,
                      representative_binding=asdict(representative_binding) if representative else None,
                      requested_depth=requested_depth, coverage=coverage, metrics=metrics,
                      recall_at_100=metrics['100']['mean_recall'],
                      recall_at_requested_depth=metrics[str(requested_depth)]['mean_recall'],
                      production_claim=False, scope='exact immutable eligible rows; base plus bounded delta')
        checkpoint()
        if _stamp(self.path) != self._stamp:
            raise CandidateUnavailable('artifact_changed')
        _write_json(self.path / 'quality.json', report)
        return report

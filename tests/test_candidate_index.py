import importlib
import json
from pathlib import Path
import subprocess
import sys
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest


class FakeIndex:
    def __init__(self, **kwargs):
        self.keys = np.empty(0, dtype=np.int64)
        self.vectors = np.empty((0, kwargs['ndim']), dtype=np.float32)

    def add(self, keys, vectors, *, threads):
        assert threads == 1
        self.keys = np.concatenate((self.keys, keys))
        self.vectors = np.concatenate((self.vectors, vectors))

    def search(self, query, count, *, threads):
        assert threads == 1
        order = np.lexsort((self.keys, -(self.vectors @ query)))[:count]
        return SimpleNamespace(keys=self.keys[order], distances=np.full(len(order), 999.0))

    def save(self, path):
        with open(path, 'wb') as stream:
            np.savez(stream, keys=self.keys, vectors=self.vectors)

    def load(self, path):
        with np.load(path, allow_pickle=False) as data:
            self.keys = data['keys']
            self.vectors = data['vectors']

    def __len__(self):
        return len(self.keys)


@pytest.fixture
def api():
    spec = importlib.util.find_spec('sfx_model_kit.candidate_index')
    assert spec is not None, 'standalone candidate-index module is required'
    return importlib.import_module(spec.name)


@pytest.fixture
def data():
    generator = np.random.default_rng(72)
    vectors = generator.normal(size=(240, 12)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    queries = generator.normal(size=(4, 12)).astype(np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    return vectors, queries


def build(api, tmp_path, data, **kwargs):
    vectors, _ = data
    identity = api.GenerationIdentity.from_vectors('model-sha', 'generation-1', vectors)
    rows = np.arange(0, len(vectors), 2, dtype=np.int64)
    return api.CandidateIndex.build(tmp_path / 'candidate', identity, vectors, rows,
                                    backend_factory=FakeIndex, **kwargs)


def qualify(index, queries, **kwargs):
    api = importlib.import_module('sfx_model_kit.candidate_index')
    scope = kwargs.setdefault('eligible_rows', index._rows)
    kwargs.setdefault('representative_binding', approved_fixture_binding(api, index, queries, scope))
    return index.measure_quality(queries, query_set_id='held-out-v1',
                                 representative=True, candidate_count=120, **kwargs)


def approved_options(index, queries, **kwargs):
    api = importlib.import_module('sfx_model_kit.candidate_index')
    scope = kwargs.pop('eligible_rows', index._rows)
    return dict(enabled=True, candidate_count=120, eligible_rows=scope,
                representative_binding=approved_fixture_binding(api, index, queries, scope), **kwargs)


def test_default_disabled_and_unmeasured_gate(api, tmp_path, data):
    index = build(api, tmp_path, data)
    assert index.search(data[1][0]).reason == 'disabled'
    assert index.search(data[1][0], enabled=True).reason == 'quality_unavailable'


def test_persistence_original_keys_and_float32_rerank(api, tmp_path, data):
    index = build(api, tmp_path, data)
    report = qualify(index, data[1], requested_depth=7)
    assert report['recall_at_100'] == 1.0
    assert report['identity']['model_id'] == 'model-sha'
    loaded = api.CandidateIndex.open(index.path, index.identity, data[0], backend_factory=FakeIndex)
    result = loaded.search(data[1][0], limit=7, **approved_options(loaded, data[1]))
    assert result.available
    rows = np.arange(0, 240, 2)
    scores = data[0][rows] @ data[1][0]
    order = np.lexsort((rows, -scores))[:7]
    assert result.row_indices == tuple(rows[order])
    np.testing.assert_allclose(result.scores, scores[order], rtol=1e-6)
    assert result.candidate_count == 120
    assert result.full_total is None


@pytest.mark.parametrize('change', ['missing', 'corrupt', 'stale', 'vectors', 'rows'])
def test_unavailable_artifacts(api, tmp_path, data, change):
    index = build(api, tmp_path, data)
    identity = index.identity
    vectors = data[0].copy()
    if change == 'missing':
        (index.path / 'index.usearch').unlink()
    elif change == 'corrupt':
        (index.path / 'index.usearch').write_bytes(b'broken')
    elif change == 'stale':
        identity = replace(identity, generation_id='different')
    elif change == 'vectors':
        vectors[0, 0] += 0.1
    else:
        (index.path / 'rows.npy').write_bytes(b'broken')
    with pytest.raises(api.CandidateUnavailable):
        api.CandidateIndex.open(index.path, identity, vectors, backend_factory=FakeIndex)


def test_synthetic_quality_never_unlocks_and_budget_is_bound(api, tmp_path, data):
    index = build(api, tmp_path, data)
    index.measure_quality(data[1], query_set_id='synthetic', representative=False, candidate_count=120)
    assert index.search(data[1][0], **approved_options(index, data[1])).reason == 'quality_unavailable'
    qualify(index, data[1])
    options = approved_options(index, data[1])
    options['candidate_count'] = 100
    assert index.search(data[1][0], **options).reason == 'quality_unavailable'


def test_low_recall_and_invalid_quality_fail_closed(api, tmp_path, data):
    index = build(api, tmp_path, data)
    index._backend.search = lambda query, count, **kwargs: SimpleNamespace(keys=np.array([0]))
    report = qualify(index, data[1])
    assert report['recall_at_100'] < .98
    assert not index.search(data[1][0], **approved_options(index, data[1])).available
    (index.path / 'quality.json').write_text('{bad', encoding='utf-8')
    loaded = api.CandidateIndex.open(index.path, index.identity, data[0], backend_factory=FakeIndex)
    assert not loaded.search(data[1][0], **approved_options(loaded, data[1])).available


def test_delta_limits_pending_and_exact_merge(api, tmp_path, data):
    index = build(api, tmp_path, data, limits=api.Limits(max_delta_rows=2, max_pending_rows=2))
    scope = np.union1d(index._rows, [1])
    qualify(index, data[1], eligible_rows=scope, delta_rows=[1])
    options = approved_options(index, data[1], eligible_rows=scope)
    assert index.search(data[1][0], delta_rows=[1, 3, 5], **options).reason == 'delta_limit'
    assert index.search(data[1][0], pending_count=3, **options).reason == 'pending_limit'
    assert index.search(data[1][0], pending_count=1, **options).reason == 'pending_unindexed'
    result = index.search(data[0][1], delta_rows=[1], **options)
    assert result.available and result.row_indices[0] == 1
    assert result.candidate_count == 121 and result.full_total is None


def test_bad_backend_keys_fail_closed(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    for keys in ([999], [1], [0, 0], [0.5]):
        index._backend.search = lambda query, count, **kwargs: SimpleNamespace(keys=np.asarray(keys))
        result = index.search(data[1][0], **approved_options(index, data[1]))
        assert result.reason == 'backend_invalid_keys'


def test_cancellation_between_batches_never_publishes(api, tmp_path, data):
    class Cancelled(Exception):
        pass

    calls = []

    def checkpoint():
        calls.append(True)
        if len(calls) == 4:
            raise Cancelled()

    with pytest.raises(Cancelled):
        build(api, tmp_path, data, limits=api.Limits(batch_rows=20), checkpoint=checkpoint)
    assert not (tmp_path / 'candidate').exists()


def test_query_and_measurement_cancellation_propagate(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])

    def cancel():
        raise InterruptedError('cancelled')

    with pytest.raises(InterruptedError):
        index.search(data[1][0], checkpoint=cancel, **approved_options(index, data[1]))
    with pytest.raises(InterruptedError):
        qualify(index, data[1], checkpoint=cancel)


def test_optional_dependency_unavailable(api, tmp_path, data, monkeypatch):
    def missing():
        raise api.CandidateUnavailable('backend_unavailable')

    monkeypatch.setattr(api, '_usearch_factory', missing)
    identity = api.GenerationIdentity.from_vectors('model', 'generation', data[0])
    with pytest.raises(api.CandidateUnavailable, match='backend_unavailable'):
        api.CandidateIndex.build(tmp_path / 'missing', identity, data[0], np.arange(240))
    assert not (tmp_path / 'missing').exists()


@pytest.mark.parametrize('rows', [[-1], [240], [0, 0], [0.5]])
def test_invalid_rows_rejected(api, tmp_path, data, rows):
    identity = api.GenerationIdentity.from_vectors('model', 'generation', data[0])
    with pytest.raises(ValueError):
        api.CandidateIndex.build(tmp_path / 'bad', identity, data[0], rows, backend_factory=FakeIndex)


def test_quality_identity_tampering_and_immutable_destination(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    quality_path = index.path / 'quality.json'
    report = json.loads(quality_path.read_text())
    report['identity']['model_id'] = 'wrong'
    quality_path.write_text(json.dumps(report), encoding='utf-8')
    loaded = api.CandidateIndex.open(index.path, index.identity, data[0], backend_factory=FakeIndex)
    assert loaded.search(data[1][0], **approved_options(loaded, data[1])).reason == 'quality_unavailable'
    with pytest.raises(api.CandidateUnavailable, match='destination_exists'):
        build(api, tmp_path, data)


def test_real_usearch_roundtrip_and_synthetic_recall(api, tmp_path):
    pytest.importorskip('usearch.index')
    generator = np.random.default_rng(91)
    vectors = generator.normal(size=(700, 32)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    queries = generator.normal(size=(12, 32)).astype(np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    identity = api.GenerationIdentity.from_vectors('synthetic-model', 'synthetic-generation', vectors)
    index = api.CandidateIndex.build(tmp_path / 'real', identity, vectors, np.arange(0, 700, 2))
    report = index.measure_quality(queries, query_set_id='synthetic-independent-91',
                                   candidate_count=256, representative=False, eligible_rows=np.arange(0, 700, 2))
    assert report['recall_at_100'] >= .98
    loaded = api.CandidateIndex.open(index.path, identity, vectors)
    assert not loaded.search(queries[0], enabled=True).available
    measured_again = loaded.measure_quality(queries, query_set_id='synthetic-independent-91',
                                            candidate_count=256, representative=False, eligible_rows=np.arange(0, 700, 2))
    assert measured_again['recall_at_100'] == report['recall_at_100']
    candidates = loaded._candidates(queries[0], 256, lambda: None)
    rows, scores = loaded._exact(queries[0], candidates, 100, lambda: None)
    np.testing.assert_allclose(scores, vectors[rows] @ queries[0], rtol=1e-6, atol=1e-7)
    assert np.all(rows % 2 == 0)


def test_benchmark_script_reports_synthetic_not_production(tmp_path):
    pytest.importorskip('usearch.index')
    script = Path(__file__).parents[1] / 'scripts' / 'benchmark_candidate_index.py'
    assert script.is_file(), 'standalone benchmark script is required'
    process = subprocess.run([sys.executable, str(script), '--synthetic-rows', '400',
                              '--dimension', '16', '--query-count', '3',
                              '--candidate-count', '200'], capture_output=True, text=True)
    assert process.returncode == 0, process.stderr + process.stdout
    report = json.loads(process.stdout)
    assert report['quality']['recall_at_100'] >= .98
    assert report['synthetic'] is True
    assert report['production_proven'] is False
    assert report['usable'] is False
    assert report['full_total'] is None


def test_rerank_checkpoint_between_batches(api, tmp_path, data):
    index = build(api, tmp_path, data, limits=api.Limits(batch_rows=20))
    qualify(index, data[1])
    calls = []

    def cancel():
        calls.append(True)
        if len(calls) == 5:
            raise InterruptedError('cancel between rerank batches')

    with pytest.raises(InterruptedError):
        index.search(data[1][0], checkpoint=cancel, **approved_options(index, data[1]))
    assert len(calls) == 5


@pytest.mark.parametrize('field,value', [('recall_at_100', float('nan')),
                                        ('recall_at_100', True), ('query_count', 0),
                                        ('query_set_id', ''), ('k', 10)])
def test_malformed_quality_cannot_unlock(api, tmp_path, data, field, value):
    index = build(api, tmp_path, data)
    report = qualify(index, data[1])
    report[field] = value
    (index.path / 'quality.json').write_text(json.dumps(report), encoding='utf-8')
    assert not index.search(data[1][0], **approved_options(index, data[1])).available


def test_cancelled_measurement_preserves_previous_evidence(api, tmp_path, data):
    index = build(api, tmp_path, data, limits=api.Limits(batch_rows=20))
    qualify(index, data[1])
    previous = (index.path / 'quality.json').read_bytes()
    calls = []

    def cancel():
        calls.append(True)
        if len(calls) == 9:
            raise InterruptedError('cancel during evaluation')

    with pytest.raises(InterruptedError):
        qualify(index, data[1], checkpoint=cancel)
    assert (index.path / 'quality.json').read_bytes() == previous


def test_snapshot_of_writable_input_and_changed_artifact(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    options = approved_options(index, data[1])
    previous = index.search(data[1][0], **options)
    data[0][:] = 0
    assert index.search(data[1][0], **options) == previous
    (index.path / 'index.usearch').unlink()
    assert index.search(data[1][0], **options).reason == 'artifact_missing'


def test_backend_version_change_requires_revalidation(api, tmp_path, data, monkeypatch):
    monkeypatch.setattr(api, '_backend_version', lambda factory: 'test-version-1')
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    monkeypatch.setattr(api, '_backend_version', lambda factory: 'test-version-2')
    with pytest.raises(api.CandidateUnavailable, match='backend_mismatch'):
        api.CandidateIndex.open(index.path, index.identity, data[0], backend_factory=FakeIndex)


def test_insufficient_candidates_after_qualification_are_unavailable(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    index._backend.search = lambda *args, **kwargs: SimpleNamespace(keys=np.array([], dtype=np.int64))
    assert index.search(data[1][0], **approved_options(index, data[1])).reason == 'insufficient_candidates'


def test_artifact_write_failure_is_explicit_unavailable(api, tmp_path, data):
    parent = tmp_path / 'not-directory'
    parent.write_text('preserve', encoding='utf-8')
    identity = api.GenerationIdentity.from_vectors('model', 'generation', data[0])
    with pytest.raises(api.CandidateUnavailable, match='artifact_write_failed'):
        api.CandidateIndex.build(parent / 'artifact', identity, data[0], np.arange(240),
                                 backend_factory=FakeIndex)
    assert parent.read_text() == 'preserve'


def test_quality_threshold_and_candidate_limit(api, tmp_path, data):
    index = build(api, tmp_path, data)
    report = qualify(index, data[1])
    report['recall_at_100'] = .97
    (index.path / 'quality.json').write_text(json.dumps(report), encoding='utf-8')
    assert not index.search(data[1][0], **approved_options(index, data[1])).available
    report['recall_at_100'] = .98
    report['recall_at_requested_depth'] = .98
    report['metrics']['100'].update(hits=[98] * len(data[1]), mean_recall=.98, min_recall=.98)
    (index.path / 'quality.json').write_text(json.dumps(report), encoding='utf-8')
    assert index.search(data[1][0], **approved_options(index, data[1])).available
    assert index.search(data[1][0], enabled=True, candidate_count=4097).reason == 'candidate_limit'


def test_checkpoint_after_save_leaves_no_published_directory(api, tmp_path, data):
    saved = []

    class SaveSignalIndex(FakeIndex):
        def save(self, path):
            super().save(path)
            saved.append(True)

    def checkpoint():
        if saved:
            raise InterruptedError('cancel after save')

    identity = api.GenerationIdentity.from_vectors('model', 'generation', data[0])
    with pytest.raises(InterruptedError):
        api.CandidateIndex.build(tmp_path / 'artifact', identity, data[0], np.arange(240),
                                 backend_factory=SaveSignalIndex, checkpoint=checkpoint)
    assert list(tmp_path.iterdir()) == []


def approved_fixture_binding(api, index, queries, eligible_rows, query_set_id='held-out-v1'):
    return api.RepresentativeBinding(
        identity=index.identity, query_set_id=query_set_id,
        queries_sha256=api.query_set_sha256(queries),
        eligible_rows_sha256=api.row_scope_sha256(eligible_rows, index.identity.row_count),
        scope_id='unit-test-only-scope', approval_id='unit-test-only-not-real-approval')


@pytest.fixture
def deep_data():
    vectors = np.column_stack((np.arange(2500, dtype=np.float32), np.zeros(2500, dtype=np.float32)))
    queries = np.array([[1, 0], [-1, 0]], dtype=np.float32)
    return vectors, queries


def deep_index(api, tmp_path, deep_data):
    identity = api.GenerationIdentity.from_vectors('test-model', 'test-generation', deep_data[0])
    return api.CandidateIndex.build(tmp_path / 'deep', identity, deep_data[0], np.arange(2500),
                                    backend_factory=FakeIndex, limits=api.Limits(batch_rows=300))


def test_top2000_quality_and_exact_rerank_roundtrip(api, tmp_path, deep_data):
    index = deep_index(api, tmp_path, deep_data)
    binding = approved_fixture_binding(api, index, deep_data[1], np.arange(2500))
    report = index.measure_quality(deep_data[1], query_set_id='held-out-v1', representative=True,
                                   representative_binding=binding, candidate_count=2200, requested_depth=2000)
    assert report['schema'] == 2
    assert report['metrics']['100']['min_recall'] == 1.0
    assert report['metrics']['2000']['min_recall'] == 1.0
    assert report['coverage']['missing_rows'] == 0
    loaded = api.CandidateIndex.open(index.path, index.identity, deep_data[0], backend_factory=FakeIndex)
    result = loaded.search(deep_data[1][0], enabled=True, candidate_count=2200, limit=2000,
                           representative_binding=binding)
    assert result.available and len(result.row_indices) == 2000
    assert result.row_indices == tuple(range(2499, 499, -1))
    np.testing.assert_array_equal(result.scores, deep_data[0][list(result.row_indices)] @ deep_data[1][0])
    assert result.full_total is None
    assert not loaded.search(deep_data[1][0], candidate_count=2200, limit=2000,
                              representative_binding=binding).available
    assert not loaded.search(deep_data[1][0], enabled=True, candidate_count=2200, limit=2000).available
    assert not loaded.search(deep_data[1][0], enabled=True, candidate_count=2200, limit=1000,
                              representative_binding=binding).available


def test_top100_evidence_cannot_unlock_top2000(api, tmp_path, deep_data):
    index = deep_index(api, tmp_path, deep_data)
    binding = approved_fixture_binding(api, index, deep_data[1], np.arange(2500))
    index.measure_quality(deep_data[1], query_set_id='held-out-v1', representative=True,
                           representative_binding=binding, candidate_count=2200)
    assert not index.search(deep_data[1][0], enabled=True, candidate_count=2200, limit=2000,
                              representative_binding=binding).available


def test_schema1_and_bare_representative_are_not_grandfathered(api, tmp_path, data):
    index = build(api, tmp_path, data)
    with pytest.raises(ValueError, match='binding'):
        index.measure_quality(data[1], query_set_id='existing-20-query-set', representative=True,
                               candidate_count=120)
    report = dict(index._evidence_scope(), schema=1, representative=True, candidate_count=120,
                  query_count=20, query_set_id='existing-20-query-set', queries_sha256='a' * 64,
                  recall_at_100=1.0, k=100)
    (index.path / 'quality.json').write_text(json.dumps(report), encoding='utf-8')
    binding = approved_fixture_binding(api, index, data[1], np.arange(0, 240, 2))
    assert not index.search(data[1][0], enabled=True, candidate_count=120,
                              eligible_rows=np.arange(0, 240, 2), representative_binding=binding).available


def test_per_query_minimum_prevents_high_mean_masking_bad_query(api, tmp_path, deep_data):
    index = deep_index(api, tmp_path, deep_data)
    queries = np.repeat(deep_data[1][:1], 20, axis=0)
    queries[-1] = deep_data[1][1]
    binding = approved_fixture_binding(api, index, queries, np.arange(2500))
    original_search = index._backend.search

    def uneven(query, count, **kwargs):
        keys = original_search(query, count, **kwargs).keys
        if query[0] < 0:
            keys = np.concatenate((keys[:100], keys[200:], np.arange(2200, 2300)))
        return SimpleNamespace(keys=keys)

    index._backend.search = uneven
    report = index.measure_quality(queries, query_set_id='held-out-v1', representative=True,
                                   representative_binding=binding, candidate_count=2200, requested_depth=2000)
    assert report['metrics']['100']['min_recall'] == 1.0
    assert report['metrics']['2000']['mean_recall'] >= .98
    assert report['metrics']['2000']['min_recall'] == .95
    assert not index.search(queries[0], enabled=True, candidate_count=2200, limit=2000,
                              representative_binding=binding).available


def test_exact_ground_truth_includes_unindexed_eligible_rows(api, tmp_path, deep_data):
    identity = api.GenerationIdentity.from_vectors('model', 'generation', deep_data[0])
    index = api.CandidateIndex.build(tmp_path / 'partial', identity, deep_data[0], np.arange(2400),
                                    backend_factory=FakeIndex)
    report = index.measure_quality(deep_data[1][:1], query_set_id='unapproved',
                                   candidate_count=2200, requested_depth=2000)
    assert report['coverage']['eligible_rows'] == 2500
    assert report['coverage']['missing_rows'] == 100
    assert report['metrics']['100']['mean_recall'] == 0.0
    assert report['metrics']['2000']['mean_recall'] == .95
    assert report['representative'] is False
    assert report['representative_binding'] is None


@pytest.mark.parametrize('change', ['query_hash', 'scope_hash', 'generation', 'query_set'])
def test_representative_binding_must_match_measurement(api, tmp_path, data, change):
    index = build(api, tmp_path, data)
    scope = np.arange(0, 240, 2)
    binding = approved_fixture_binding(api, index, data[1], scope)
    if change == 'query_hash':
        binding = replace(binding, queries_sha256='b' * 64)
    elif change == 'scope_hash':
        binding = replace(binding, eligible_rows_sha256='b' * 64)
    elif change == 'generation':
        binding = replace(binding, identity=replace(index.identity, generation_id='stale'))
    else:
        binding = replace(binding, query_set_id='different')
    with pytest.raises(ValueError, match='binding'):
        index.measure_quality(data[1], query_set_id='held-out-v1', representative=True,
                               representative_binding=binding, candidate_count=120, eligible_rows=scope)
    assert not (index.path / 'quality.json').exists()


def test_incomplete_coverage_rejected_even_when_recall_is_perfect(api, tmp_path, deep_data):
    index = api.CandidateIndex.build(tmp_path / 'partial',
        api.GenerationIdentity.from_vectors('model', 'generation', deep_data[0]),
        deep_data[0], np.arange(1, 2500), backend_factory=FakeIndex)
    queries = deep_data[1][:1]
    binding = approved_fixture_binding(api, index, queries, np.arange(2500))
    report = index.measure_quality(queries, query_set_id='held-out-v1', representative=True,
                                   representative_binding=binding, candidate_count=2200, requested_depth=2000)
    assert report['metrics']['2000']['min_recall'] == 1.0
    assert report['coverage']['missing_rows'] == 1
    assert not index.search(queries[0], enabled=True, candidate_count=2200, limit=2000,
                              representative_binding=binding).available


def test_scope_and_delta_are_bound_not_postfiltered(api, tmp_path, data):
    index = build(api, tmp_path, data)
    scope = np.union1d(np.arange(0, 240, 2), [1])
    binding = approved_fixture_binding(api, index, data[1], scope)
    report = index.measure_quality(data[1], query_set_id='held-out-v1', representative=True,
        representative_binding=binding, candidate_count=120, eligible_rows=scope, delta_rows=[1])
    assert report['coverage']['covered_rows'] == 121
    options = dict(enabled=True, candidate_count=120, representative_binding=binding, eligible_rows=scope)
    assert index.search(data[0][1], delta_rows=[1], **options).row_indices[0] == 1
    assert not index.search(data[0][1], **options).available
    options['eligible_rows'] = scope[:-1]
    assert index.search(data[0][1], delta_rows=[1], **options).reason == 'unsupported_filtered_scope'


def test_small_scope_reports_effective_depth_honestly(api, tmp_path, data):
    index = build(api, tmp_path, data)
    scope = np.arange(0, 240, 2)
    binding = approved_fixture_binding(api, index, data[1], scope)
    report = index.measure_quality(data[1], query_set_id='held-out-v1', representative=True,
        representative_binding=binding, candidate_count=2200, requested_depth=2000, eligible_rows=scope)
    assert report['metrics']['2000']['effective_depth'] == 120
    result = index.search(data[1][0], enabled=True, candidate_count=2200, limit=2000,
                           representative_binding=binding, eligible_rows=scope)
    assert result.available and len(result.row_indices) == 120 and result.full_total is None


def test_top2000_benchmark_stays_unapproved():
    pytest.importorskip('usearch.index')
    script = Path(__file__).parents[1] / 'scripts' / 'benchmark_candidate_index.py'
    process = subprocess.run([sys.executable, str(script), '--synthetic-rows', '2500',
                              '--dimension', '16', '--query-count', '3',
                              '--candidate-count', '2200', '--requested-depth', '2000'],
                             capture_output=True, text=True)
    assert process.returncode == 0, process.stderr + process.stdout
    report = json.loads(process.stdout)
    assert report['quality']['requested_depth'] == 2000
    assert report['quality']['metrics']['2000']['effective_depth'] == 2000
    assert report['quality']['representative_binding'] is None
    assert not report['usable'] and not report['production_proven']


def test_benchmark_rejects_bare_representative_flag():
    script = Path(__file__).parents[1] / 'scripts' / 'benchmark_candidate_index.py'
    process = subprocess.run([sys.executable, str(script), '--vectors', 'not-read.npy',
        '--queries', 'not-read.npy', '--model-id', 'model', '--generation-id', 'generation',
        '--query-set-id', 'existing-20', '--representative'], capture_output=True, text=True)
    assert process.returncode == 2
    assert 'representative-binding' in process.stderr


def test_approved_binding_cannot_be_swapped_at_search(api, tmp_path, data):
    index = build(api, tmp_path, data)
    qualify(index, data[1])
    options = approved_options(index, data[1])
    options['representative_binding'] = replace(options['representative_binding'], approval_id='different-review')
    assert not index.search(data[1][0], **options).available


def test_forged_aggregate_minimum_cannot_hide_per_query_failure(api, tmp_path, data):
    index = build(api, tmp_path, data)
    report = qualify(index, data[1])
    report['metrics']['100']['hits'][0] = 97
    (index.path / 'quality.json').write_text(json.dumps(report), encoding='utf-8')
    assert not index.search(data[1][0], **approved_options(index, data[1])).available


def test_result_coverage_gap_blocks_even_at_point98_recall(api, tmp_path, data):
    index = build(api, tmp_path, data)
    original_search = index._backend.search
    index._backend.search = lambda query, count, **kwargs: original_search(query, 98, **kwargs)
    report = qualify(index, data[1])
    assert report['metrics']['100']['min_recall'] == .98
    assert report['metrics']['100']['min_result_coverage'] == .98
    assert not index.search(data[1][0], **approved_options(index, data[1])).available


def test_query_count_bound_and_binding_json_roundtrip(api, tmp_path, data):
    index = build(api, tmp_path, data, limits=api.Limits(max_quality_queries=3))
    with pytest.raises(api.CandidateUnavailable, match='quality_query_limit'):
        qualify(index, data[1])
    binding = approved_fixture_binding(api, index, data[1], index._rows)
    from dataclasses import asdict
    assert api.RepresentativeBinding.from_dict(json.loads(json.dumps(asdict(binding)))) == binding
    with pytest.raises(ValueError, match='binding'):
        api.RepresentativeBinding.from_dict({'identity': {}})

import numpy as np
import pytest

from sfx_model_kit.vector_search import VectorSearchCache


def legacy(parts, limit, strict):
    unique = {}
    for ids, scores in parts:
        for file_id, score in zip(ids.tolist(), scores.tolist()):
            unique[file_id] = max(unique.get(file_id, score if strict else -1), score)
    return sorted(unique.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


@pytest.mark.parametrize('strict', [False, True])
@pytest.mark.parametrize('limit', [0, 1, 2000, 20000])
def test_merge_matches_legacy_with_overlapping_generations(strict, limit):
    generator = np.random.default_rng(49)
    parts = [(generator.integers(1, 15000, 10000),
              generator.integers(-8, 8, 10000).astype(np.float32) / 4)
             for _ in range(3)]
    assert VectorSearchCache._merge_scores(parts, limit, strict) == legacy(parts, limit, strict)


def test_merge_empty():
    assert VectorSearchCache._merge_scores([], 10, False) == []
    assert VectorSearchCache._merge_scores([(np.array([], dtype=np.int64), np.array([], dtype=np.float32))], 10, False) == []


def test_merge_keeps_legacy_nonfinite_behavior():
    parts = [(np.array([1, 2, 1, 3, 2]), np.array([np.nan, .2, .3, np.inf, np.nan]))]
    assert VectorSearchCache._merge_scores(parts, 10, False) == legacy(parts, 10, False)


def test_merge_preserves_first_signed_zero_for_duplicate_ids():
    parts = [(np.array([1, 2, 3, 1, 2, 3]), np.array([-0., -1., -.5, 0., -0., .7], dtype=np.float32)),
             (np.array([2, 3]), np.array([0., -0.], dtype=np.float32))]
    expected = legacy(parts, 10, True)
    actual = VectorSearchCache._merge_scores(parts, 10, True)
    assert np.asarray(actual, dtype=np.float64).tobytes() == np.asarray(expected, dtype=np.float64).tobytes()


def test_cancelled_merge_does_not_materialize_arrays(monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    context = RequestContext()
    context.cancel()
    monkeypatch.setattr(np, 'concatenate', lambda *args: pytest.fail('Cancelled work allocated arrays'))
    with request_context(context), pytest.raises(RequestCancelled):
        VectorSearchCache._merge_scores([], 10, False)


def test_nonfinite_merge_observes_cancellation_during_materialization(monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    context = RequestContext()
    original = np.concatenate

    def cancelled_concatenate(*args, **kwargs):
        result = original(*args, **kwargs)
        context.cancel()
        return result

    monkeypatch.setattr(np, 'concatenate', cancelled_concatenate)
    parts = [(np.array([1, 2]), np.array([np.nan, .5]))]
    with request_context(context), pytest.raises(RequestCancelled):
        VectorSearchCache._merge_scores(parts, 2, False)

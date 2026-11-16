import numpy as np
import pytest

from sfx_model_kit.vector_search import GenerationMapping, VectorSearchCache
from test_vector_search_contract import catalog


def mapping(revision=1, ids=(5, 2, 9, 2)):
    return GenerationMapping(('matrix', 8192, 1, 1, 1, 4, revision), np.arange(len(ids)), np.array(ids, dtype=np.int64))


def test_repeated_scope_reuses_exact_positions(monkeypatch):
    cache = VectorSearchCache()
    current = mapping()
    allowed = np.array([2, 9], dtype=np.int64)
    first = cache._selected_positions('generation', current, allowed)
    np.testing.assert_array_equal(first, [1, 2, 3])
    assert not first.flags.writeable
    monkeypatch.setattr(np, 'searchsorted', lambda *args, **kwargs: pytest.fail('Repeated membership computation'))
    assert cache._selected_positions('generation', current, allowed.copy()) is first


def test_mapping_revision_scope_and_generation_identity_are_separate():
    cache = VectorSearchCache()
    allowed = np.array([2], dtype=np.int64)
    np.testing.assert_array_equal(cache._selected_positions('first', mapping(), allowed), [1, 3])
    np.testing.assert_array_equal(cache._selected_positions('first', mapping(2, (2, 5, 9, 8)), allowed), [0])
    np.testing.assert_array_equal(cache._selected_positions('second', mapping(1, (9, 5, 2, 8)), allowed), [2])
    np.testing.assert_array_equal(cache._selected_positions('first', mapping(), np.array([5], np.int64)), [0])


def test_retirement_clear_and_bounded_payload():
    cache = VectorSearchCache(max_selection_bytes=512)
    for identifier in range(30):
        cache._selected_positions(str(identifier), mapping(), np.array([2], np.int64))
        assert cache.cached_selection_bytes <= 512
    cache._discard('29')
    assert not any(key[0] == '29' for key in cache.selections)
    cache.clear()
    assert not cache.selections and cache.cached_selection_bytes == 0


def test_disabled_cache_and_empty_scope_do_not_change_membership():
    cache = VectorSearchCache(max_selection_bytes=0)
    np.testing.assert_array_equal(cache._selected_positions('generation', mapping(), np.array([], np.int64)), [])
    np.testing.assert_array_equal(cache._selected_positions('generation', mapping(), np.array([2], np.int64)), [1, 3])
    assert not cache.selections


def test_changing_queries_and_scopes_match_uncached_search(catalog):
    cached = VectorSearchCache()
    uncached = VectorSearchCache(max_selection_bytes=0)
    random = np.random.default_rng(723)
    for iteration in range(30):
        query = random.normal(size=512).astype(np.float32)
        query /= np.linalg.norm(query)
        allowed = {identifier for identifier in range(1, 9) if random.random() > .3}
        assert cached.search(catalog, query, allowed, 8, strict_scores=True) == uncached.search(catalog, query, allowed, 8, strict_scores=True)


def test_cancelled_computation_does_not_publish_selection(monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    cache = VectorSearchCache()
    context = RequestContext()
    original = np.searchsorted

    def cancel_after_lookup(*args, **kwargs):
        result = original(*args, **kwargs)
        context.cancel()
        return result

    monkeypatch.setattr(np, 'searchsorted', cancel_after_lookup)
    with request_context(context), pytest.raises(RequestCancelled):
        cache._selected_positions('generation', mapping(), np.array([2], np.int64))
    assert not cache.selections and cache.cached_selection_bytes == 0

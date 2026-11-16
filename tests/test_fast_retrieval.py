from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from sfx_model_kit.fast_retrieval import candidates
from sfx_model_kit.request_context import RequestCancelled


def setup_search(rows):
    manager = SimpleNamespace(search=Mock(return_value=rows), refresh=Mock())
    service = SimpleNamespace(ann_preview=manager, _semantic=Mock(return_value=[(7, .6)]))
    return service, np.ones(512, dtype=np.float32), set(range(10000))


def test_ready_index_never_scores_all_allowed_files():
    service, query, allowed = setup_search([(2, .8), (3, .7)])
    result, diagnostic = candidates(service, None, query, allowed, [(7, 1.)])
    assert result == [(2, .8), (3, .7), (7, .6)]
    service._semantic.assert_called_once_with(None, query, {7}, 1, strict_scores=True)
    assert diagnostic['backend'] == 'approximate'
    assert diagnostic['scopeCount'] == 10000
    assert diagnostic['candidateLimit'] == 6096


@pytest.mark.parametrize('rows', [None, []])
def test_unavailable_or_empty_index_returns_explicit_fallback(rows):
    service, query, allowed = setup_search(rows)
    result, diagnostic = candidates(service, None, query, allowed, [])
    assert result is None
    assert diagnostic['backend'] == 'complete'
    assert diagnostic['fallbackReason']
    service._semantic.assert_not_called()


def test_scope_and_duplicate_scores_are_respected():
    service, query, allowed = setup_search([(2, .6), (2, .8), (10001, .9)])
    result, _ = candidates(service, None, query, allowed, [])
    assert result == [(2, .8)]


@pytest.mark.parametrize('score', [float('nan'), float('inf'), 1.1])
def test_invalid_candidate_is_not_published(score):
    service, query, allowed = setup_search([(2, score)])
    result, diagnostic = candidates(service, None, query, allowed, [])
    assert result is None and diagnostic['fallbackReason'] == 'invalid_candidates'


def test_keyword_rescoring_is_bounded():
    service, query, allowed = setup_search([(9999, .8)])
    candidates(service, None, query, allowed, [(identifier, .9) for identifier in range(4000)])
    assert len(service._semantic.call_args.args[2]) == 2000


def test_small_scopes_use_complete_search():
    service, query, _ = setup_search([(2, .8)])
    result, diagnostic = candidates(service, None, query, {2}, [])
    assert result is None and diagnostic['fallbackReason'] == 'small_scope'
    service.ann_preview.search.assert_not_called()


def test_cancellation_is_not_downgraded_to_fallback():
    service, query, allowed = setup_search([])
    service.ann_preview.search.side_effect = RequestCancelled()
    with pytest.raises(RequestCancelled):
        candidates(service, None, query, allowed, [])

import numpy as np
import pytest

from sfx_model_kit import retrieval_policy as oracle
from sfx_model_kit import retrieval_policy_accelerated as accelerated


@pytest.mark.parametrize('count', [8192, 8193, 24000])
@pytest.mark.parametrize('mode', ['hybrid', 'semantic'])
@pytest.mark.parametrize('policy_mode', ['auto', 'focused', 'manual'])
def test_large_policy_is_exact(count, mode, policy_mode):
    random = np.random.default_rng(73)
    semantic = list(enumerate(random.uniform(-1, 1, count).tolist()))
    semantic.extend([(0, 1.000001), (1, -1.000001), (count + 2, 0.2)])
    ranked = [(identifier, float(count - identifier)) for identifier in range(count + 8)]
    keyword = [(identifier, .8) for identifier in range(0, count, 7)]
    policy = dict(version=1, mode=policy_mode)
    if policy_mode == 'manual':
        policy['threshold'] = .2
    options = dict(mode=mode, has_query=True)
    expected = oracle.apply_retrieval_policy(ranked, keyword, semantic, policy, **options)
    actual = accelerated.apply_retrieval_policy(ranked, keyword, semantic, policy, **options)
    assert actual == expected
    assert all(actual_row is expected_row for actual_row, expected_row in zip(actual[0], expected[0]))
    catalog = accelerated.apply_catalog_retrieval_policy(ranked, keyword, semantic, policy, **options)
    assert catalog == expected
    assert all(actual_row is expected_row for actual_row, expected_row in zip(catalog[0], expected[0]))


def test_large_numeric_batch_does_not_use_python_score_loop(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError('large numeric policy fell back to Python')

    monkeypatch.setattr(oracle, '_decision_score', unexpected)
    semantic = [(identifier, .5) for identifier in range(10000)]
    result, diagnostics = accelerated.apply_retrieval_policy(
        semantic, [], semantic, dict(version=1, mode='focused'), mode='semantic', has_query=True)
    assert result == semantic
    assert diagnostics['threshold'] == .5


@pytest.mark.parametrize('score', [float('nan'), float('inf'), 1.1, True, '0.5'])
def test_invalid_scores_are_rejected(score):
    semantic = [(identifier, .5) for identifier in range(8192)] + [(9000, score)]
    with pytest.raises(ValueError):
        accelerated.apply_retrieval_policy(semantic, [], semantic, dict(version=1, mode='auto'),
                                           mode='semantic', has_query=True)


@pytest.mark.parametrize('score', [float('nan'), float('inf'), -float('inf'), 1.1, -1.1])
def test_catalog_numeric_boundary_retains_range_validation(score):
    semantic = [(identifier, .5) for identifier in range(8192)] + [(9000, score)]
    with pytest.raises(ValueError):
        accelerated.apply_catalog_retrieval_policy(semantic, [], semantic,
            dict(version=1, mode='focused'), mode='hybrid', has_query=True)


@pytest.mark.parametrize('options', [dict(mode='keyword', has_query=True),
                                   dict(mode='hybrid', has_query=False),
                                   dict(mode='hybrid', has_query=True, semantic_failed=True)])
def test_skipped_policy_keeps_original_behavior(options):
    semantic = [(identifier, .5) for identifier in range(9000)]
    for policy in (None, dict(version=1, mode='focused')):
        assert accelerated.apply_retrieval_policy(semantic, [], semantic, policy, **options) == oracle.apply_retrieval_policy(semantic, [], semantic, policy, **options)

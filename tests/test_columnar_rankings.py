import struct

import numpy as np
import pytest

from sfx_model_kit import native_rank, native_rank_accelerated, retrieval_policy
from sfx_model_kit.retrieval_policy_accelerated import apply_catalog_retrieval_policy


@pytest.mark.parametrize('count', [5, 8192, 12001])
@pytest.mark.parametrize('policy', [None, {'version': 1, 'mode': 'focused'},
    {'version': 1, 'mode': 'auto'}, {'version': 1, 'mode': 'manual', 'threshold': .2}])
@pytest.mark.parametrize('mode', ['hybrid', 'semantic'])
def test_columnar_policy_matches_complete_oracle_bits(count, policy, mode):
    random = np.random.default_rng(33)
    semantic = list(zip(random.integers(-count, count, count).tolist(), random.uniform(-1, 1, count).tolist()))
    semantic += [(0, -0.0), (0, .99), (count, .2)]
    keyword = dict(zip(range(count - 200, count + 200), random.random(400).tolist()))
    expected = native_rank.fuse_rankings(semantic, keyword)
    expected, diagnostics = retrieval_policy.apply_retrieval_policy(expected, list(keyword.items()), semantic,
        policy, mode=mode, has_query=True)
    columns = native_rank_accelerated.fuse_catalog_rankings(semantic, keyword, sort_results=False, columnar=True)
    actual, observed = apply_catalog_retrieval_policy(columns, list(keyword.items()), semantic,
        policy, mode=mode, has_query=True)
    actual.sort(key=lambda row: row[1], reverse=True)
    assert actual == expected
    assert observed == diagnostics
    assert b''.join(struct.pack('d', row[1]) for row in actual) == b''.join(struct.pack('d', row[1]) for row in expected)


def test_only_retained_rows_are_materialized(monkeypatch):
    semantic = [(identifier, identifier / 10000) for identifier in range(10000)]
    columns = native_rank_accelerated.fuse_catalog_rankings(semantic, {}, sort_results=False, columnar=True)
    assert isinstance(columns, native_rank_accelerated.NumericRankings)
    sizes = []
    original = native_rank_accelerated.NumericRankings.to_rows

    def measured(self):
        sizes.append(len(self))
        return original(self)

    monkeypatch.setattr(native_rank_accelerated.NumericRankings, 'to_rows', measured)
    actual, diagnostics = apply_catalog_retrieval_policy(columns, [], semantic,
        {'version': 1, 'mode': 'manual', 'threshold': .99}, mode='semantic', has_query=True)
    assert len(actual) == 100
    assert sizes == [100]
    assert diagnostics['candidateCount'] == 10000


@pytest.mark.parametrize('options', [dict(mode='keyword', has_query=True),
    dict(mode='hybrid', has_query=False), dict(mode='hybrid', has_query=True, semantic_failed=True)])
def test_columnar_bypass_returns_complete_plain_rows(options):
    semantic = [(identifier, .7) for identifier in reversed(range(9000))]
    columns = native_rank_accelerated.fuse_catalog_rankings(semantic, {}, sort_results=False, columnar=True)
    assert not columns.identifiers.flags.writeable and not columns.scores.flags.writeable
    actual, diagnostics = apply_catalog_retrieval_policy(columns, [], semantic,
        {'version': 1, 'mode': 'focused'}, **options)
    expected = native_rank.fuse_rankings(semantic, {})
    assert isinstance(actual, list) and actual == expected
    assert not diagnostics['applied']

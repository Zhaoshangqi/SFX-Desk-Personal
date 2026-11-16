import importlib
from collections import UserDict
import math
import os
import struct
import statistics
import time

import numpy as np
import pytest

from sfx_model_kit import native_rank


def accelerated():
    return importlib.import_module("sfx_model_kit.native_rank_accelerated")


def assert_exact(actual, expected):
    assert len(actual) == len(expected)
    assert [pair[0] for pair in actual] == [pair[0] for pair in expected]
    assert b"".join(struct.pack("d", pair[1]) for pair in actual) == b"".join(struct.pack("d", pair[1]) for pair in expected)


@pytest.mark.parametrize("size", [4, 12000])
def test_deferred_sort_preserves_bits_and_stable_filter_order(size):
    semantic = [(identifier, (identifier % 10) / 10) for identifier in reversed(range(size))]
    lexical = {identifier: .9 for identifier in range(0, size + 120, 3)}
    expected = native_rank.fuse_rankings(semantic, lexical)
    actual = accelerated().fuse_rankings(semantic, lexical, sort_results=False)
    accepted = {identifier for identifier, score in semantic if score >= .6} | set(lexical)
    actual = sorted((row for row in actual if row[0] in accepted), key=lambda row: row[1], reverse=True)
    assert_exact(actual, [row for row in expected if row[0] in accepted])


@pytest.mark.parametrize("seed", range(8))
def test_catalog_fusion_matches_every_score_bit_and_tie(seed):
    random = np.random.default_rng(seed)
    semantic = list(zip(random.integers(-20000, 20000, 12000).tolist(), random.uniform(-1, 1, 12000).tolist()))
    lexical = dict(zip(random.integers(-24000, 24000, 2000).tolist(), random.random(2000).tolist()))
    assert_exact(accelerated().fuse_catalog_rankings(semantic, lexical), native_rank.fuse_rankings(semantic, lexical))


def test_catalog_fusion_keeps_nonfinite_validation():
    with pytest.raises(ValueError, match='finite'):
        accelerated().fuse_catalog_rankings([(index, float('nan')) for index in range(9000)], {})


@pytest.mark.parametrize("seed", range(12))
def test_randomized_large_fusion_matches_oracle_bits_and_order(seed):
    rng = np.random.default_rng(seed)
    ids = rng.integers(-20000, 20000, 12000).tolist()
    scores = rng.uniform(-1, 1, len(ids)).tolist()
    semantic = list(zip(ids, scores))
    text = dict(zip(rng.integers(-24000, 24000, 2500).tolist(), rng.uniform(-1, 1, 2500).tolist()))
    assert_exact(accelerated().fuse_rankings(semantic, text), native_rank.fuse_rankings(semantic, text))


@pytest.mark.parametrize("maximum", [.69, .7, .9])
def test_threshold_neighbors_duplicate_maximum_and_stable_ties(maximum):
    values = [-0.0, 0.0, -.5, .55 * maximum, .65, .7]
    values += [math.nextafter(value, direction) for value in values[:] for direction in (-math.inf, math.inf)]
    semantic = [(index, min(values[index % len(values)], maximum)) for index in range(12000)]
    semantic += [(0, maximum)]
    text = {index: [.85, math.nextafter(.85, 0), .0, 1.0][index % 4] for index in range(12500)}
    assert_exact(accelerated().fuse_rankings(semantic, text), native_rank.fuse_rankings(semantic, text))


def test_text_only_cap_and_semantic_text_ties_keep_insertion_order():
    semantic = [(index, 0.0) for index in reversed(range(12000))]
    text = {index: 0.0 for index in reversed(range(13000))}
    result = accelerated().fuse_rankings(semantic, text)
    assert_exact(result, native_rank.fuse_rankings(semantic, text))
    assert len(result) == 12100


@pytest.mark.parametrize("location", ["semantic", "duplicate", "text", "discarded_text"])
@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_scores_rejected_even_if_not_selected(location, invalid):
    semantic = [(index, .5) for index in range(12000)]
    text = {index: .5 for index in range(12000, 12200)}
    if location == "semantic":
        semantic[0] = (0, invalid)
    elif location == "duplicate":
        semantic.append((0, invalid))
    else:
        text[12199 if location == "discarded_text" else 0] = invalid
    with pytest.raises(ValueError, match="finite"):
        accelerated().fuse_rankings(semantic, text)


@pytest.mark.parametrize("semantic,text", [
    ([(1, .8)], {2: .4}),
    ([("string", .2)] * 12000, {}),
    ([(2**80, .2)] * 12000, {}),
    ([(True, .2)] * 12000, {1: .4}),
    ([(1, ".2")] * 12000, {}),
    ([(1, .2)] * 12000, {"other": .4}),
    ([[1, .2]] * 12000, {}),
    ([(1, .2)] * 12000, UserDict({2: .5})),
])
def test_small_or_unsupported_inputs_use_oracle(monkeypatch, semantic, text):
    module = accelerated()
    expected = native_rank.fuse_rankings(semantic, text)
    calls = []
    original = native_rank.fuse_rankings

    def oracle(rows, lexical):
        calls.append(True)
        return original(rows, lexical)

    monkeypatch.setattr(native_rank, "fuse_rankings", oracle)
    assert_exact(module.fuse_rankings(iter(semantic), text), expected)
    assert calls == [True]


def test_large_supported_input_uses_fast_path_without_mutating_inputs(monkeypatch):
    semantic = [(index, .5) for index in range(12000)]
    text = {index: .8 for index in range(100)}
    expected = native_rank.fuse_rankings(semantic, text)
    module = accelerated()
    monkeypatch.setattr(native_rank, "fuse_rankings", lambda *args: pytest.fail("Large supported input fell back"))
    assert_exact(module.fuse_rankings(semantic, text), expected)
    assert semantic == [(index, .5) for index in range(12000)]
    assert text == {index: .8 for index in range(100)}


def test_overflow_in_fusion_is_rejected_like_oracle():
    semantic = [(index, .5) for index in range(12000)]
    semantic[0] = (0, -1e308)
    with pytest.raises(ValueError, match="finite"):
        native_rank.fuse_rankings(semantic, {0: 1e308})
    with pytest.raises(ValueError, match="finite"):
        accelerated().fuse_rankings(semantic, {0: 1e308})


@pytest.mark.parametrize("score", [-1.0, -0.0, 0.0, 5e-324, 1e-300, 1e308])
def test_extreme_finite_scores_and_int64_boundaries(score):
    semantic = [(index, score) for index in range(12000)]
    semantic[0] = (-(2**63), score)
    semantic[-1] = (2**63 - 1, score)
    text = {-(2**63): -0.0, 2**63 - 1: 1.0}
    assert_exact(accelerated().fuse_rankings(semantic, text), native_rank.fuse_rankings(semantic, text))


def test_cancelled_request_stops_before_large_fusion():
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        accelerated().fuse_rankings([(index, .5) for index in range(12000)], {})


@pytest.mark.parametrize("operation", ["unique", "argsort"])
def test_cancellation_after_numpy_step_does_not_return_results(monkeypatch, operation):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    module = accelerated()
    context = RequestContext()
    original = getattr(module.np, operation)

    def cancel_after_step(*args, **kwargs):
        result = original(*args, **kwargs)
        context.cancel()
        return result

    monkeypatch.setattr(module.np, operation, cancel_after_step)
    with request_context(context), pytest.raises(RequestCancelled):
        module.fuse_rankings([(index % 10000, .5) for index in range(12000)], {})


@pytest.mark.skipif(os.environ.get("SFX_RANK_BENCHMARK") != "1", reason="Opt-in synthetic fusion benchmark")
@pytest.mark.parametrize("size", [238000, 500000, 1000000])
def test_full_result_benchmark(size):
    rng = np.random.default_rng(20260922)
    semantic = list(zip(rng.permutation(size).tolist(), np.sort(rng.uniform(-1, 1, size))[::-1].tolist()))
    text = dict(zip(rng.choice(size + 4000, 2000, replace=False).tolist(), rng.random(2000).tolist()))
    timings = {"oracle": [], "accelerated": []}
    module = accelerated()
    for repetition in range(3):
        started = time.perf_counter()
        expected = native_rank.fuse_rankings(semantic, text)
        timings["oracle"].append(time.perf_counter() - started)
        started = time.perf_counter()
        actual = module.fuse_rankings(semantic, text)
        timings["accelerated"].append(time.perf_counter() - started)
        assert_exact(actual, expected)
        del actual, expected
    original = statistics.median(timings["oracle"])
    optimized = statistics.median(timings["accelerated"])
    print(f"\n{size}: oracle={original:.6f}s accelerated={optimized:.6f}s speedup={original / optimized:.3f}x")

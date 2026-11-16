import ast
import copy
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/retrieval_policy.py"
AUTO = {"version": 1, "mode": "auto"}
ALL = {"version": 1, "mode": "all"}


def test_pure_policy_module_is_available():
    assert MODULE_PATH.is_file(), "Pure retrieval policy module has not been implemented"


@pytest.fixture
def policy():
    assert MODULE_PATH.is_file(), "Pure retrieval policy module has not been implemented"
    spec = importlib.util.spec_from_file_location("retrieval_policy_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def manual(threshold):
    return {"version": 1, "mode": "manual", "threshold": threshold}


def population(scores):
    semantic = [(file_id, score) for file_id, score in enumerate(scores, start=1)]
    ranked = [(file_id, 1.0 / (60 + file_id)) for file_id, _ in semantic]
    return ranked, semantic


def assert_survivors(actual, original, expected_ids):
    assert [file_id for file_id, _ in actual] == expected_ids
    expected = {file_id: row for row in original for file_id in [row[0]]}
    for row in actual:
        assert row is expected[row[0]]
        if row[1] is not None:
            assert struct.pack("!d", row[1]) == struct.pack("!d", expected[row[0]][1])


def assert_diagnostics(diagnostics, **expected):
    assert diagnostics.items() >= {
        "version": 1, "algorithm": "clap-tail-v1", "scoreDomain": "clap_similarity",
    }.items()
    for field, value in expected.items():
        assert diagnostics[field] == value, field
    assert diagnostics["acceptedCount"] + diagnostics["excludedCount"] == diagnostics["candidateCount"]


def test_module_uses_only_pure_standard_library_imports(policy):
    source = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    imports = set()
    for node in ast.walk(source):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
    assert imports <= {"__future__", "math", "statistics"}
    assert callable(policy.normalize_retrieval_policy)
    assert callable(policy.apply_retrieval_policy)


@pytest.mark.parametrize("value", [None, ALL])
def test_legacy_and_explicit_all_normalize_to_omission(policy, value):
    assert policy.normalize_retrieval_policy(value) is None


@pytest.mark.parametrize("value", [AUTO, manual(-1), manual(0), manual(1), manual(0.375)])
def test_explicit_policy_normalization_is_idempotent_and_does_not_mutate(policy, value):
    original = copy.deepcopy(value)
    normalized = policy.normalize_retrieval_policy(value)
    assert normalized == original
    assert normalized is not value
    assert value == original
    if value["mode"] == "manual":
        assert type(normalized["threshold"]) is float
    assert policy.normalize_retrieval_policy(normalized) == normalized


@pytest.mark.parametrize("threshold", [-0.0, 0.0, 0])
def test_manual_zero_has_one_canonical_value_and_json(policy, threshold):
    original = manual(threshold)
    before = json.dumps(original, sort_keys=True, allow_nan=False)
    normalized = policy.normalize_retrieval_policy(original)
    positive_zero = policy.normalize_retrieval_policy(manual(0.0))
    assert normalized == positive_zero
    assert json.dumps(normalized, sort_keys=True, allow_nan=False) == json.dumps(positive_zero, sort_keys=True, allow_nan=False)
    assert type(normalized["threshold"]) is float
    assert math.copysign(1.0, normalized["threshold"]) == 1.0
    assert json.dumps(original, sort_keys=True, allow_nan=False) == before


@pytest.mark.parametrize("value", [
    False, True, 0, 1, "all", [], {}, {"mode": "auto"}, {"version": 1},
    {"version": True, "mode": "auto"}, {"version": 1.0, "mode": "auto"},
    {"version": "1", "mode": "auto"}, {"version": 2, "mode": "auto"},
    {"version": 1, "mode": "AUTO"}, {"version": 1, "mode": None},
    {"version": 1, "mode": []}, {"version": 1, "mode": {}},
    {"version": 1, "mode": "manual"}, {**ALL, "threshold": 0.2},
    {**AUTO, "threshold": 0.2}, {**AUTO, "extra": 0}, {**manual(0.2), "extra": 0},
    manual(None), manual(True), manual(False), manual("0.2"), manual([]), manual({}),
    manual(float("nan")), manual(float("inf")), manual(float("-inf")),
    manual(1.000001), manual(-1.000001), manual(10 ** 400),
])
def test_invalid_policy_is_rejected_without_mutation(policy, value):
    before = repr(value)
    with pytest.raises(ValueError):
        policy.normalize_retrieval_policy(value)
    assert repr(value) == before


class LengthOnlyList(list):
    def __iter__(self):
        raise AssertionError("Bypass must not inspect or validate candidate rows")

    def __getitem__(self, key):
        raise AssertionError("Bypass must not inspect or validate candidate rows")


@pytest.mark.parametrize("selection", [None, ALL])
@pytest.mark.parametrize("mode,has_query,failed", [
    ("hybrid", True, False), ("semantic", True, False), ("audio", True, False),
    ("keyword", True, False), ("hybrid", False, False), ("semantic", True, True),
])
def test_all_is_identity_without_score_validation_or_population_statistics(policy, selection, mode, has_query, failed):
    ranked = LengthOnlyList([(8, None), (2, -0.0), (7, float("nan"))])
    keyword = LengthOnlyList([(8, 7.0)])
    semantic = LengthOnlyList([(2, float("inf")), (7, 25.0)])
    result, diagnostics = policy.apply_retrieval_policy(
        ranked, keyword, semantic, selection, mode=mode, has_query=has_query, semantic_failed=failed,
    )
    assert result is ranked
    assert "distribution" not in diagnostics
    assert_diagnostics(diagnostics, requestedMode="all", applied=False, reason="all_candidates",
                       threshold=None, candidateCount=3, semanticCandidateCount=2,
                       semanticAcceptedCount=2, keywordCandidateCount=1, acceptedCount=3,
                       excludedCount=0, keywordRetainedBelowThreshold=0)


@pytest.mark.parametrize("mode,has_query,failed,reason", [
    ("keyword", True, False, "keyword_only"),
    ("hybrid", False, False, "browse"),
    ("semantic", False, False, "browse"),
    ("audio", False, False, "browse"),
    ("hybrid", True, True, "semantic_unavailable"),
])
@pytest.mark.parametrize("selection", [AUTO, manual(0.5)])
def test_inapplicable_gates_preserve_baseline_without_inspecting_scores(policy, mode, has_query, failed, reason, selection):
    ranked = LengthOnlyList([(3, None), (9, -0.0)])
    keyword = LengthOnlyList([(3, 1.0), (9, 0.5)])
    semantic = LengthOnlyList([])
    result, diagnostics = policy.apply_retrieval_policy(
        ranked, keyword, semantic, selection, mode=mode, has_query=has_query, semantic_failed=failed,
    )
    assert result is ranked
    assert "distribution" not in diagnostics
    assert_diagnostics(diagnostics, requestedMode=selection["mode"], applied=False, reason=reason,
                       threshold=None, candidateCount=2, semanticCandidateCount=0,
                       semanticAcceptedCount=0, keywordCandidateCount=2, acceptedCount=2,
                       excludedCount=0, keywordRetainedBelowThreshold=0)


@pytest.mark.parametrize("selection", [AUTO, manual(0.5)])
@pytest.mark.parametrize("mode", ["hybrid", "semantic", "audio"])
def test_no_semantic_candidates_have_no_threshold_or_invented_matches(policy, selection, mode):
    ranked = [(5, 1.0 / 61)] if mode == "hybrid" else []
    keyword = [(5, 4.0)] if mode == "hybrid" else []
    result, diagnostics = policy.apply_retrieval_policy(ranked, keyword, [], selection, mode=mode, has_query=True)
    assert result is ranked
    assert "distribution" not in diagnostics
    assert_diagnostics(diagnostics, requestedMode=selection["mode"], applied=False,
                       reason="no_semantic_candidates", threshold=None, semanticCandidateCount=0,
                       semanticAcceptedCount=0, acceptedCount=len(ranked), excludedCount=0,
                       keywordRetainedBelowThreshold=0)


def test_invalid_option_is_rejected_even_when_scores_would_be_bypassed(policy):
    with pytest.raises(ValueError):
        policy.apply_retrieval_policy([], [], [], {**ALL, "threshold": 0.1}, mode="keyword", has_query=False)


@pytest.mark.parametrize("mode", ["semantic", "audio"])
def test_manual_gate_is_inclusive_and_filters_raw_similarity_not_rrf(policy, mode):
    ranked = [(4, 0.0001), (2, 100.0), (1, -0.0), (3, 0.001)]
    semantic = [(2, 0.499999999999), (3, 0.5), (1, 0.5), (4, 0.9)]
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, manual(0.5), mode=mode, has_query=True)
    assert_survivors(result, ranked, [4, 1, 3])
    assert "distribution" not in diagnostics
    assert_diagnostics(diagnostics, requestedMode="manual", applied=True, reason="manual_threshold",
                       threshold=0.5, candidateCount=4, semanticCandidateCount=4,
                       semanticAcceptedCount=3, keywordCandidateCount=0, acceptedCount=3,
                       excludedCount=1, keywordRetainedBelowThreshold=0)


@pytest.mark.parametrize("selection", [manual(0.5), AUTO])
def test_hybrid_retains_below_gate_and_metadata_only_keywords_with_full_fusion_scores(policy, selection):
    ranked = [(9, 2.0 / 61), (2, 1.0 / 62 + 1.0 / 63), (3, 1.0 / 64), (1, 1.0 / 65)]
    keyword = [(9, 8.0), (2, 7.0), (1, 6.0)]
    semantic = [(1, 0.9), (2, 0.1), (3, 0.05)]
    before = copy.deepcopy((ranked, keyword, semantic, selection))
    result, diagnostics = policy.apply_retrieval_policy(ranked, keyword, semantic, selection, mode="hybrid", has_query=True)
    assert_survivors(result, ranked, [9, 2, 1])
    assert (ranked, keyword, semantic, selection) == before
    assert_diagnostics(diagnostics, candidateCount=4, semanticCandidateCount=3,
                       semanticAcceptedCount=1, keywordCandidateCount=3, acceptedCount=3,
                       excludedCount=1, keywordRetainedBelowThreshold=2)


def test_nonhybrid_modes_do_not_rescue_keyword_ids(policy):
    ranked = [(9, 0.9), (1, 0.01), (2, 0.5)]
    result, diagnostics = policy.apply_retrieval_policy(
        ranked, [(9, 8.0), (2, 7.0)], [(1, 0.9), (2, 0.1)], manual(0.5), mode="semantic", has_query=True,
    )
    assert_survivors(result, ranked, [1])
    assert_diagnostics(diagnostics, acceptedCount=1, excludedCount=2, keywordRetainedBelowThreshold=0)


@pytest.mark.parametrize("count,threshold,reason", [
    (1, 0.2, "auto_small_sample"), (31, 0.2, "auto_small_sample"),
    (32, 0.4, "auto_distribution"), (80, 0.4, "auto_distribution"),
])
def test_auto_population_boundary_and_flat_distribution(policy, count, threshold, reason):
    ranked, semantic = population([0.4] * count)
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="semantic", has_query=True)
    assert_survivors(result, ranked, list(range(1, count + 1)))
    assert_diagnostics(diagnostics, requestedMode="auto", applied=True, reason=reason,
                       threshold=threshold, acceptedCount=count, excludedCount=0)
    assert diagnostics["distribution"] == {"count": count, "median": 0.4, "mad": 0.0}


def test_auto_uses_scaled_mad_of_entire_scoped_population(policy):
    scores = [0.1] * 8 + [0.2] * 8 + [0.3] * 8 + [0.4] * 7 + [0.9]
    ranked, semantic = population(scores)
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="semantic", has_query=True)
    assert diagnostics["threshold"] == pytest.approx(0.25 + 3 * 1.4826 * 0.1)
    assert diagnostics["distribution"]["median"] == pytest.approx(0.25)
    assert diagnostics["distribution"]["mad"] == pytest.approx(0.1)
    assert_survivors(result, ranked, [32])
    assert_diagnostics(diagnostics, reason="auto_distribution", semanticAcceptedCount=1, acceptedCount=1, excludedCount=31)


def test_auto_threshold_caps_at_one_and_admits_boundary_ties(policy):
    ranked, semantic = population([-1.0] * 15 + [0.5] * 15 + [1.0, 1.0])
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="audio", has_query=True)
    assert diagnostics["distribution"] == {"count": 32, "median": 0.5, "mad": 0.5}
    assert_diagnostics(diagnostics, threshold=1.0, semanticAcceptedCount=2, acceptedCount=2)
    assert_survivors(result, ranked, [31, 32])


@pytest.mark.parametrize("count", [1, 31, 32, 128])
@pytest.mark.parametrize("score", [-0.8, 0.0, 0.199999999])
def test_auto_floor_never_lowers_to_peak_or_pads_results(policy, count, score):
    ranked, semantic = population([score] * count)
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="semantic", has_query=True)
    assert result == []
    assert_diagnostics(diagnostics, threshold=0.2, semanticAcceptedCount=0, acceptedCount=0, excludedCount=count)


def test_manual_never_pads_empty_results(policy):
    ranked, semantic = population([0.1, 0.2, 0.3])
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, manual(0.8), mode="semantic", has_query=True)
    assert result == []
    assert_diagnostics(diagnostics, threshold=0.8, acceptedCount=0, excludedCount=3)


@pytest.mark.parametrize("mode", ["semantic", "hybrid", "audio"])
def test_manual_membership_is_monotonic_as_threshold_increases(policy, mode):
    ranked, semantic = population([-1.0, -0.5, 0.0, 0.2, 0.5, 0.5, 1.0])
    keyword = [(2, 8.0), (4, 7.0)] if mode == "hybrid" else []
    previous = set(range(1, 8))
    for threshold in [-1, -0.5, 0, 0.2, 0.5, 0.75, 1]:
        result, diagnostics = policy.apply_retrieval_policy(ranked, keyword, semantic, manual(threshold), mode=mode, has_query=True)
        actual = {file_id for file_id, _ in result}
        assert actual <= previous
        assert_survivors(result, ranked, [file_id for file_id, _ in ranked if file_id in actual])
        assert diagnostics["acceptedCount"] == len(actual)
        previous = actual


@pytest.mark.parametrize("selection", [AUTO, manual(0.2)])
def test_gate_inputs_are_unmodified_and_diagnostics_do_not_alias_options(policy, selection):
    ranked, semantic = population([0.1] * 32 + [0.8])
    keyword = [(1, 5.0)]
    before = copy.deepcopy((ranked, keyword, semantic, selection))
    result, diagnostics = policy.apply_retrieval_policy(ranked, keyword, semantic, selection, mode="hybrid", has_query=True)
    assert (ranked, keyword, semantic, selection) == before
    diagnostics["threshold"] = -1.0
    if "distribution" in diagnostics:
        diagnostics["distribution"]["median"] = -1.0
    result.clear()
    assert (ranked, keyword, semantic, selection) == before


def test_auto_uses_full_population_not_rank_order_keyword_boosts_or_front_slice(policy):
    ranked, semantic = population([0.4] * 16 + [0.6] * 16 + [0.1] * 96)
    baseline, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="semantic", has_query=True)
    assert_survivors(baseline, ranked, list(range(1, 33)))
    assert diagnostics["distribution"] == {"count": 128, "median": 0.1, "mad": 0.0}
    changed_ranking = [(file_id, 100.0 + file_id) for file_id, _ in reversed(ranked)]
    changed, other = policy.apply_retrieval_policy(
        changed_ranking, [(128, 200.0)], list(reversed(semantic)), AUTO, mode="hybrid", has_query=True,
    )
    assert_survivors(changed, changed_ranking, [128, *range(32, 0, -1)])
    assert other["threshold"] == diagnostics["threshold"] == 0.2
    assert other["distribution"] == diagnostics["distribution"]
    assert other["semanticAcceptedCount"] == diagnostics["semanticAcceptedCount"] == 32


def test_candidate_permutations_keep_identical_threshold_membership_and_diagnostics(policy):
    ranked, semantic = population([0.1] * 8 + [0.2] * 8 + [0.3] * 8 + [0.4] * 7 + [0.9])
    keyword = [(2, 4.0), (32, 5.0)]
    expected, diagnostics = policy.apply_retrieval_policy(ranked, keyword, semantic, AUTO, mode="hybrid", has_query=True)
    for candidate_order in [semantic, list(reversed(semantic)), semantic[::2] + semantic[1::2]]:
        actual, observed = policy.apply_retrieval_policy(ranked, list(reversed(keyword)), candidate_order, AUTO, mode="hybrid", has_query=True)
        assert actual == expected
        assert observed == diagnostics
    reversed_ranking = list(reversed(ranked))
    actual, observed = policy.apply_retrieval_policy(reversed_ranking, keyword, semantic, AUTO, mode="hybrid", has_query=True)
    assert actual == list(reversed(expected))
    assert observed == diagnostics


@pytest.mark.parametrize("selection", [AUTO, manual(0.5)])
@pytest.mark.parametrize("score", [
    float("nan"), float("inf"), float("-inf"), 1.001, -1.001,
    math.nextafter(1 + 1e-5, math.inf), math.nextafter(-1 - 1e-5, -math.inf),
    True, False, None, "0.5", [], {},
])
def test_enabled_semantic_gate_rejects_invalid_raw_scores_without_mutation(policy, selection, score):
    ranked = [(1, 0.01)]
    semantic = [(1, score)]
    before = repr((ranked, semantic, selection))
    with pytest.raises(ValueError):
        policy.apply_retrieval_policy(ranked, [], semantic, selection, mode="semantic", has_query=True)
    assert repr((ranked, semantic, selection)) == before


@pytest.mark.parametrize("selection", [AUTO, manual(0.2)])
def test_hybrid_does_not_hide_invalid_similarity_behind_keyword_rescue(policy, selection):
    with pytest.raises(ValueError):
        policy.apply_retrieval_policy([(1, 0.1)], [(1, 5.0)], [(1, float("nan"))], selection, mode="hybrid", has_query=True)


@pytest.mark.parametrize("threshold,expected_ids", [(-1.0, [1, 2, 3, 4, 5]), (1.0, [1, 2, 3])])
def test_roundoff_is_clipped_only_for_decisions_and_never_raw_output(policy, threshold, expected_ids):
    raw = [1.000000238, 1 + 1e-5, 1.0, -1 - 1e-5, -1.0]
    ranked, semantic = population(raw)
    before = [struct.pack("!d", score) for _, score in semantic]
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, manual(threshold), mode="audio", has_query=True)
    assert_survivors(result, ranked, expected_ids)
    assert [struct.pack("!d", score) for _, score in semantic] == before
    assert diagnostics["semanticAcceptedCount"] == len(expected_ids)


@pytest.mark.parametrize("score,expected_median,kept", [(1.000000238, 1.0, 32), (-1.000000238, -1.0, 0)])
def test_auto_statistics_use_clipped_roundoff_without_mutating_inputs(policy, score, expected_median, kept):
    ranked, semantic = population([score] * 32)
    result, diagnostics = policy.apply_retrieval_policy(ranked, [], semantic, AUTO, mode="audio", has_query=True)
    assert diagnostics["distribution"] == {"count": 32, "median": expected_median, "mad": 0.0}
    assert diagnostics["threshold"] == (1.0 if kept else 0.2)
    assert len(result) == kept
    assert all(raw_score == score for _, raw_score in semantic)

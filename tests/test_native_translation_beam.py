import ast
import importlib.util
import math
import sys
from functools import cache
from pathlib import Path

import numpy as np
import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/native_translation_beam.py"


@cache
def beam_module():
    assert MODULE_PATH.is_file(), "Native four-beam decoder has not been implemented"
    spec = importlib.util.spec_from_file_location("native_translation_beam_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def hidden_state():
    return np.arange(6, dtype=np.float32).reshape(1, 2, 3)


def peaked_logits(sequences, hidden):
    return np.tile(np.array([10, 1, 0, -1, -2, -3, -4, -5, -6, 20], np.float32), (4, 1))


def test_public_api_and_no_artifact_runtime_dependencies():
    module = beam_module()
    assert callable(module.decode)
    assert module.BEAMS == 4
    assert module.VERSION == "native-four-beam-v1"
    assert module.TIE_POLICY == "low-index-native-order-unverified"
    imports = set()
    source = MODULE_PATH.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
    assert imports <= {"__future__", "math", "dataclasses", "numpy"}
    assert ".cache" not in source


def test_four_seed_beams_use_float32_finite_sentinel():
    state = beam_module()._initial_state(9)
    assert state.live == [[9]] * 4
    assert state.finished == [[9]] * 4
    np.testing.assert_array_equal(state.live_scores, [0, -1e9, -1e9, -1e9])
    np.testing.assert_array_equal(state.finished_scores, [-1e9] * 4)
    assert state.live_scores.dtype == state.finished_scores.dtype == np.float32
    assert state.flags == [False] * 4
    assert state.finished_lengths == [0] * 4
    state.live[0].append(1)
    assert state.live[1] == [9]


@pytest.mark.parametrize("values", [
    [100.123, 99.00001, -4, -np.inf],
    [0, 0, 0, 0],
    [-300, -301, -350, -400],
    [1e6, 1e6 - 0.125, 1e6 - 1, -1e6],
])
def test_log_softmax_matches_native_float32_delta_double_order_exactly(values):
    module = beam_module()
    logits = np.asarray(values, np.float32)
    maximum = np.max(logits)
    total = 0.0
    for value in logits:
        total += math.exp(float(np.float32(value - maximum)))
    denominator = math.log(total) + float(maximum)
    expected = (logits.astype(np.float64) - denominator).astype(np.float32)
    actual = module._log_softmax(logits)
    np.testing.assert_array_equal(actual, expected)
    assert actual.dtype == np.float32


def scalar_log_softmax_reference(values):
    values = np.asarray(values, dtype=np.float32)
    maximum = np.max(values)
    with np.errstate(over="ignore"):
        differences = np.subtract(values, maximum, dtype=np.float32)
    total = 0.0
    for difference in differences:
        total += math.exp(float(difference))
    denominator = math.log(total) + float(maximum)
    with np.errstate(over="ignore"):
        return (values.astype(np.float64) - denominator).astype(np.float32)


def test_normalization_avoids_python_iteration_over_numpy_scalars(monkeypatch):
    module = beam_module()
    values = np.linspace(-30, 0, 65001, dtype=np.float32)
    expected = scalar_log_softmax_reference(values)
    subtract = module.np.subtract

    class NoScalarIteration(np.ndarray):
        def __iter__(self):
            raise AssertionError("Batch-convert differences instead of iterating 65001 NumPy scalars")

    def instrument_subtract(*args, **kwargs):
        return subtract(*args, **kwargs).view(NoScalarIteration)

    monkeypatch.setattr(module.np, "subtract", instrument_subtract)
    actual = module._log_softmax(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


@pytest.mark.parametrize("maximum_first", [True, False])
def test_ordered_sum_keeps_native_loss_of_tiny_terms(maximum_first):
    values = np.r_[np.float32(0), np.full(65000, -37, dtype=np.float32)]
    if not maximum_first:
        values = values[::-1]
    actual = beam_module()._log_softmax(values)
    expected = scalar_log_softmax_reference(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))
    maximum_score = actual[0 if maximum_first else -1]
    if maximum_first:
        assert maximum_score == 0
        terms = np.fromiter(map(math.exp, values.tolist()), dtype=np.float64)
        assert -math.log(float(np.sum(terms))) < 0
    else:
        assert maximum_score < 0


@pytest.mark.parametrize("scale", [0.000001, 0.1, 1, 10, 100, 10000])
def test_large_random_normalization_has_bitwise_scalar_parity(scale):
    values = np.random.default_rng(20260909).normal(0, scale, 65001).astype(np.float32)
    actual = beam_module()._log_softmax(values)
    expected = scalar_log_softmax_reference(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


@pytest.mark.parametrize("center", [0, -0.69314718, -16.635532, -37, -745, 1e6])
def test_adjacent_float32_values_and_rounding_boundaries_match_scalar(center):
    center = np.float32(center)
    neighbors = [
        np.nextafter(center, np.float32(-np.inf)),
        center,
        np.nextafter(center, np.float32(np.inf)),
    ]
    values = np.r_[np.float32(0), np.tile(neighbors, 21666)].astype(np.float32)
    actual = beam_module()._log_softmax(values)
    expected = scalar_log_softmax_reference(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


@pytest.mark.parametrize("values", [
    np.zeros(65001, dtype=np.float32),
    np.r_[np.float32(0), np.linspace(-700, -800, 65000, dtype=np.float32)],
    np.array([np.finfo(np.float32).max, -np.finfo(np.float32).max, 0, -np.inf], np.float32),
    np.array([0], np.float32),
    np.array([-0.0, 0, -np.inf], np.float32),
])
def test_degenerate_and_extreme_normalization_has_bitwise_scalar_parity(values):
    actual = beam_module()._log_softmax(values)
    expected = scalar_log_softmax_reference(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


def test_normalization_keeps_math_exp_not_numpy_exp(monkeypatch):
    values = np.array([0, -0.000001, -1, -40, -745, -np.inf], dtype=np.float32)
    expected = scalar_log_softmax_reference(values)

    def reject_numpy_exp(*args, **kwargs):
        raise AssertionError("NumPy exp is not proven bitwise identical across supported runtimes")

    monkeypatch.setattr(beam_module().np, "exp", reject_numpy_exp)
    actual = beam_module()._log_softmax(values)
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


def test_mask_only_pad_and_normalize_twice_without_mutating_logits():
    module = beam_module()
    logits = np.array([[8, 7, 6, 10]], np.float32)
    original = logits.copy()
    actual = module._prepare_scores(logits, 1, 0, 3)
    expected = module._log_softmax(logits[0])
    expected[3] = -np.inf
    expected = module._log_softmax(expected)
    np.testing.assert_array_equal(actual[0], expected)
    assert np.isfinite(actual[0, :3]).all()
    assert np.isneginf(actual[0, 3])
    assert actual[0, 0] > actual[0, 1]
    np.testing.assert_array_equal(logits, original)


def test_eos_forced_at_127_not_126():
    module = beam_module()
    logits = np.array([[1, 5, 4, 3]], np.float32)
    assert np.argmax(module._prepare_scores(logits, 126, 0, 3)[0]) == 1
    np.testing.assert_array_equal(module._prepare_scores(logits, 127, 0, 3), [[0, -np.inf, -np.inf, -np.inf]])


@pytest.mark.parametrize("count", [1, 4, 8, 100])
def test_partial_selection_is_exact_full_low_index_sort(count):
    module = beam_module()
    random = np.random.default_rng(23)
    values = random.integers(-50, 0, 100).astype(np.float32)
    values[70:90] = -1e9
    values[90:] = -np.inf
    expected = np.lexsort((np.arange(len(values)), -values))[:count]
    np.testing.assert_array_equal(module._rank_top(values, count), expected)


def test_all_equal_scores_resolve_to_low_indices():
    np.testing.assert_array_equal(beam_module()._rank_top(np.full(100, -1e9, np.float32), 8), np.arange(8))


def test_finished_retention_replaces_instead_of_stopping_at_first_four():
    module = beam_module()
    state = module._initial_state(20)
    state.finished = [[20, token, 0] for token in (8, 9, 10, 11)]
    state.finished_scores = np.array([-0.4, -0.8, -1.2, -1.6], np.float32)
    state.flags = [True] * 4
    state.finished_lengths = [2] * 4
    candidates = [[20, token, 0] for token in range(1, 9)]
    module._retain_finished(state, candidates, np.array([-0.3, -0.6, -0.9, -1.5, -2, -3, -4, -5], np.float32), [True] * 8, [2] * 8, 2)
    np.testing.assert_allclose(state.finished_scores, [-0.15, -0.3, -0.4, -0.45], rtol=0, atol=3e-8)
    assert state.finished == [candidates[0], candidates[1], [20, 8, 0], candidates[2]]


def test_eos_candidates_outside_top_four_cannot_be_finished_winners():
    module = beam_module()
    state = module._initial_state(20)
    candidates = [[20, token, 0] for token in range(1, 9)]
    module._retain_finished(state, candidates, np.arange(-1, -9, -1, dtype=np.float32), [False] * 4 + [True] * 4, [2] * 8, 2)
    assert not any(state.flags)
    np.testing.assert_array_equal(state.finished_scores, [-1e9] * 4)


def test_score_gate_is_strict_and_respects_missing_finished_slot():
    module = beam_module()
    state = module._initial_state(20)
    state.flags = [True] * 4
    state.finished_scores = np.array([-0.1, -0.2, -0.3, -0.4], np.float32)
    state.live_scores[0] = -0.6
    assert module._should_continue(state, [False] * 8, 2, 128)
    state.live_scores[0] = -0.8
    assert not module._should_continue(state, [False] * 8, 2, 128)
    state.flags[-1] = False
    assert module._should_continue(state, [False] * 8, 2, 128)
    assert not module._should_continue(state, [True] * 8, 2, 128)
    assert not module._should_continue(state, [False] * 8, 127, 128)


def test_finish_oracle_is_last_token_or_cap_not_contains_eos():
    module = beam_module()
    sequences = [[9, 0], [9, 0, 2], [9, 3]]
    assert module._finish_flags(sequences, 0, False) == [True, False, False]
    assert module._finish_flags(sequences, 0, True) == [True] * 3
    with pytest.raises(ValueError, match="empty"):
        module._finish_flags([[]], 0, True)


def test_first_step_eos_is_allowed_and_stripped_from_content():
    assert beam_module().decode(peaked_logits, hidden_state(), 9, 0, 9) == []


def test_synthetic_continuation_beats_best_of_first_four_finished():
    calls = []

    def decoder(sequences, hidden):
        calls.append(sequences.shape[1])
        logits = np.full((4, 10), -30, np.float32)
        for index, sequence in enumerate(sequences):
            if len(sequence) == 1:
                logits[index, :4] = np.log(np.array([0.3, 0.4, 0.2, 0.1], np.float32))
            elif len(sequence) == 2:
                probabilities = (0.1, 0.9) if sequence[1] == 1 else (0.99, 0.01)
                logits[index, [0, 4]] = np.log(np.asarray(probabilities, np.float32))
            else:
                logits[index, 0] = 0
        return logits

    result = beam_module().decode(decoder, hidden_state(), 9, 0, 9)
    assert result == [1, 4]
    assert calls == [1, 2, 3]
    assert math.log(0.4 * 0.9) / 3 > math.log(0.2 * 0.99) / 2


def test_callback_receives_four_int64_sequences_repeated_memory_and_no_input_mutation():
    original = hidden_state()
    snapshot = original.copy()

    def decoder(sequences, hidden):
        assert sequences.dtype == np.int64
        assert sequences.shape[0] == 4
        assert sequences[:, 0].tolist() == [9] * 4
        if sequences.shape[1] == 1:
            assert sequences.tolist() == [[9]] * 4
        assert hidden.dtype == np.float32
        np.testing.assert_array_equal(hidden, np.repeat(original, 4, axis=0))
        return peaked_logits(sequences, hidden)

    beam_module().decode(decoder, original, 9, 0, 9)
    np.testing.assert_array_equal(original, snapshot)


def test_generated_start_is_not_masked_but_is_filtered_from_output():
    def decoder(sequences, hidden):
        logits = np.full((4, 10), -40, np.float32)
        logits[:, 1 if sequences.shape[1] == 1 else 0] = 0
        return logits

    assert beam_module().decode(decoder, hidden_state(), 1, 0, 9) == []


def test_content_filter_removes_all_three_special_ids_at_every_position():
    sequence = [9, 2, 9, 3, 0, 4, 8, 5, 0]
    assert beam_module()._content_ids(sequence, 9, 0, 8) == [2, 3, 4, 5]
    assert sequence == [9, 2, 9, 3, 0, 4, 8, 5, 0]


def test_content_filter_preserves_all_other_ids_without_piece_blacklist():
    assert beam_module()._content_ids([9, 1, 2, 1, 0], 9, 0, 9) == [1, 2, 1]


def test_decoder_cancellation_propagates_without_another_inference():
    class Cancelled(Exception):
        pass

    calls = []

    def decoder(sequences, hidden):
        calls.append(sequences.shape[1])
        raise Cancelled("cancelled in caller checkpoint")

    with pytest.raises(Cancelled):
        beam_module().decode(decoder, hidden_state(), 9, 0, 9)
    assert calls == [1]


def test_default_native_cap_makes_127_calls_and_forces_final_eos():
    calls = []

    def decoder(sequences, hidden):
        calls.append(sequences.shape[1])
        logits = np.full((4, 10), -100, np.float32)
        logits[:, 0] = -1000
        logits[:, 1] = 0
        return logits

    result = beam_module().decode(decoder, hidden_state(), 9, 0, 9)
    assert calls == list(range(1, 128))
    assert result == [1] * 126


def test_shorter_total_bound_uses_cap_finish_without_stripping_content():
    def decoder(sequences, hidden):
        logits = np.full((4, 10), -100, np.float32)
        logits[:, 0] = -1000
        logits[:, 1] = 0
        return logits

    assert beam_module().decode(decoder, hidden_state(), 9, 0, 9, max_length=4) == [1, 1, 1]


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, 1e100])
def test_nonfinite_or_float32_overflow_logits_rejected(value):
    def decoder(sequences, hidden):
        logits = np.zeros((4, 10), np.float64)
        logits[0, 0] = value
        return logits

    with pytest.raises(ValueError, match="logits"):
        beam_module().decode(decoder, hidden_state(), 9, 0, 9)


@pytest.mark.parametrize("shape", [(10,), (1, 10), (4, 2, 10), (4, 0), (4, 9)])
def test_decoder_shape_or_special_token_range_rejected(shape):
    with pytest.raises(ValueError):
        beam_module().decode(lambda sequences, hidden: np.zeros(shape, np.float32), hidden_state(), 9, 0, 9)


@pytest.mark.parametrize("length", [0, 1, 129, -1, 3.5, True])
def test_invalid_total_length_rejected(length):
    with pytest.raises(ValueError):
        beam_module().decode(peaked_logits, hidden_state(), 9, 0, 9, max_length=length)


@pytest.mark.parametrize("ids", [(-1, 0, 9), (9, -1, 9), (9, 0, -1), (9.5, 0, 9), (True, 0, 9)])
def test_invalid_special_ids_rejected(ids):
    with pytest.raises(ValueError):
        beam_module().decode(peaked_logits, hidden_state(), *ids)


@pytest.mark.parametrize("hidden", [np.zeros((2, 2, 3)), np.array(1), np.array([[np.nan]])])
def test_invalid_encoder_batch_or_nonfinite_state_rejected(hidden):
    with pytest.raises(ValueError):
        beam_module().decode(peaked_logits, hidden, 9, 0, 9)


@pytest.mark.parametrize("values", [[], [[1, 2]], [-np.inf, -np.inf], [np.nan, 1], [np.inf, 1]])
def test_invalid_normalizer_input_rejected(values):
    with pytest.raises(ValueError):
        beam_module()._log_softmax(values)

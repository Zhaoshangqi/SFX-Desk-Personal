import math

import numpy as np
import pytest

from sfx_model_kit import exact_math
from sfx_model_kit.native_translation_beam import _log_softmax, _prepare_scores


@pytest.mark.parametrize('seed', range(12))
def test_native_exp_and_softmax_preserve_every_bit(seed):
    random = np.random.default_rng(seed)
    values = np.concatenate((random.uniform(-800, 0, 65000).astype(np.float32),
                             np.array([-np.inf, -0., 0., -745., -1e-40], np.float32)))
    assert exact_math.available(), 'Build the exact-math component before running native parity tests'
    expected = np.fromiter(map(math.exp, values.tolist()), dtype=np.float64)
    assert exact_math.exp_terms(values).tobytes() == expected.tobytes()
    assert _log_softmax(values, exp_terms=exact_math.exp_terms).tobytes() == _log_softmax(values).tobytes()


def test_missing_component_uses_original_scalar_math(monkeypatch):
    monkeypatch.setattr(exact_math, '_native', lambda: None)
    values = np.array([-np.inf, -10, -0., 0.], np.float32)
    assert exact_math.exp_terms(values).tobytes() == np.array([math.exp(float(value)) for value in values], np.float64).tobytes()


@pytest.mark.parametrize('length', [1, 126, 127])
def test_full_beam_probabilities_remain_bit_exact(length):
    values = np.random.default_rng(43).normal(size=(4, 65000)).astype(np.float32)
    assert _prepare_scores(values, length, 0, 3, exact_math.exp_terms).tobytes() == _prepare_scores(values, length, 0, 3).tobytes()


def test_mismatched_native_math_is_rejected(monkeypatch):
    class WrongLibrary:
        def __init__(self):
            def wrong(source, target, count):
                for index in range(count):
                    target[index] = 0
                return 0
            self.sfx_exp_f32_f64 = wrong

    exact_math._native.cache_clear()
    try:
        monkeypatch.setattr(exact_math.ctypes, 'CDLL', lambda path: WrongLibrary())
        assert exact_math._native() is None
    finally:
        exact_math._native.cache_clear()

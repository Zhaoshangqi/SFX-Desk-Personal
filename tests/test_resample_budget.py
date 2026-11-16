import numpy as np
import pytest

from sfx_model_kit import audio


def test_upsampling_budget_is_checked_before_scipy_allocation(monkeypatch):
    monkeypatch.setattr(audio, 'MAX_DECODE_BYTES', 16)
    with pytest.raises(audio.AudioMemoryLimitError, match='no partial result'):
        audio.resample_audio(np.ones(4, dtype=np.float32), 24000, 48000)


def test_in_budget_resampling_keeps_full_exact_output():
    from scipy.signal import resample_poly
    source = np.random.default_rng(12).normal(size=10003).astype(np.float32)
    expected = resample_poly(source, 160, 147)
    actual = audio.resample_audio(source, 44100)
    np.testing.assert_array_equal(expected.view(np.uint32), actual.view(np.uint32))

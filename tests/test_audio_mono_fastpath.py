import numpy as np
import pytest

from sfx_model_kit import audio


@pytest.mark.parametrize('channels', [1, 2, 3, 6])
def test_decode_mono_exact_float32_samples(monkeypatch, channels):
    random = np.random.default_rng(123)
    waveform = random.standard_normal((10003, channels)).astype(np.float32)
    waveform[:5] = np.asarray([-0., np.nan, np.inf, -np.inf, 1e-45], dtype=np.float32)[:, None]
    with np.errstate(all='ignore'):
        expected = np.nan_to_num(waveform.mean(axis=1, dtype=np.float32))
    monkeypatch.setattr(audio.sf, 'read', lambda *args, **kwargs: (waveform, 96000))
    with np.errstate(all='ignore'):
        actual, rate = audio.load_audio_mono('unused.wav')
    assert rate == 96000
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))
    assert actual.flags.c_contiguous


@pytest.mark.parametrize('channels', [1, 2])
def test_common_channels_avoid_generic_axis_reduction(monkeypatch, channels):
    class CheckedArray(np.ndarray):
        def mean(self, *args, **kwargs):
            raise AssertionError('generic reduction on common-channel hot path')
    waveform = np.ones((100, channels), dtype=np.float32).view(CheckedArray)
    monkeypatch.setattr(audio.sf, 'read', lambda *args, **kwargs: (waveform, 48000))
    result, _ = audio.load_audio_mono('unused.wav')
    np.testing.assert_array_equal(result, np.ones(100, dtype=np.float32))


@pytest.mark.parametrize('channels', [1, 2])
def test_mixing_arbitrary_float_bits(channels):
    random = np.random.default_rng(735)
    waveform = random.integers(0, 2**32, size=(200003, channels), dtype=np.uint32).view(np.float32)
    with np.errstate(all='ignore'):
        expected = np.nan_to_num(waveform.mean(axis=1, dtype=np.float32))
        actual = np.nan_to_num(audio.mix_audio_mono(waveform))
    np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))


@pytest.mark.parametrize('channels', [1, 2, 6])
def test_mixing_does_not_mutate_or_alias_input(channels):
    waveform = np.arange(120, dtype=np.float32).reshape(-1, channels)
    original = waveform.copy()
    waveform.flags.writeable = False
    actual = audio.mix_audio_mono(waveform)
    assert not np.shares_memory(actual, waveform)
    np.testing.assert_array_equal(waveform, original)

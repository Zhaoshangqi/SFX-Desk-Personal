import threading

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio, gpu_components, runtime as runtime_module


@pytest.mark.parametrize('rate', [24000, 44100, 96000])
@pytest.mark.parametrize('duration', [.25, 10, 12])
def test_network_gpu_selects_only_long_resampling(tmp_path, monkeypatch, rate, duration):
    monkeypatch.delenv('SFX_SCAN_PREFETCH_RESAMPLE', raising=False)
    monkeypatch.setattr(gpu_components, 'network_sources', lambda paths: True)
    path = tmp_path / 'network.wav'
    sf.write(path, np.random.default_rng(17).normal(0, .1, (int(rate * duration), 2)), rate)
    waveform, original_rate = audio.load_audio_mono(path)
    expected = list(audio.iter_model_windows(waveform, original_rate))
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.providers = ['CUDAExecutionProvider']
    runtime.audio_window_workers = 4
    threads = []
    original = audio.resample_audio

    def resample(*args, **kwargs):
        threads.append(threading.current_thread().name)
        return original(*args, **kwargs)

    monkeypatch.setattr(audio, 'resample_audio', resample)
    prefetch = runtime.start_audio_prefetch([path])
    try:
        prepared, prepared_rate = prefetch.take(path)
        assert prepared_rate == (48000 if duration > 10 else rate)
        if duration > 10:
            assert threads and all(name.startswith('sfx-audio-prefetch') for name in threads)
        else:
            assert not threads
        actual = list(audio.iter_model_windows(prepared, prepared_rate))
        assert len(actual) == len(expected)
        for current, reference in zip(actual, expected):
            assert current[:2] == reference[:2]
            np.testing.assert_array_equal(current[2].view('u4'), reference[2].view('u4'))
    finally:
        prefetch.close()


@pytest.mark.parametrize('mode,providers,workers', [('0', ['CUDAExecutionProvider'], 4), ('auto', ['CPUExecutionProvider'], 4), ('auto', ['CUDAExecutionProvider'], 1)])
def test_long_network_rollback_and_cpu_keep_original_rate(tmp_path, monkeypatch, mode, providers, workers):
    monkeypatch.setenv('SFX_SCAN_PREFETCH_RESAMPLE', mode)
    monkeypatch.setattr(gpu_components, 'network_sources', lambda paths: True)
    path = tmp_path / 'rollback.wav'
    sf.write(path, np.zeros(12 * 24000, dtype=np.float32), 24000)
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.providers = providers
    runtime.audio_window_workers = workers
    prefetch = runtime.start_audio_prefetch([path])
    try:
        assert prefetch.take(path)[1] == 24000
    finally:
        prefetch.close()


@pytest.mark.parametrize('durations,expected', [([], False), ([None], False), ([10000], False), ([10001], True), ([12000, 60000], True), ([12000, 1000], False), ([12000, None], False)])
def test_only_all_long_batches_enable_network_overlap(durations, expected):
    assert gpu_components.long_audio_batch([{'duration_ms': duration} for duration in durations]) is expected


def test_mixed_batch_retains_original_network_loader(tmp_path, monkeypatch):
    monkeypatch.delenv('SFX_SCAN_PREFETCH_RESAMPLE', raising=False)
    monkeypatch.setattr(gpu_components, 'network_sources', lambda paths: True)
    path = tmp_path / 'long-in-mixed-batch.wav'
    sf.write(path, np.zeros(12 * 24000, dtype=np.float32), 24000)
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.providers = ['CUDAExecutionProvider']
    runtime.audio_window_workers = 4
    runtime.scan_long_audio_prefetch = False
    prefetch = runtime.start_audio_prefetch([path])
    try:
        assert prefetch.take(path)[1] == 24000
    finally:
        prefetch.close()

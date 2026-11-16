import threading
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit.audio_prefetch import AudioPrefetch
from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit import audio, runtime as runtime_module
from test_index_progress_regressions import harness


def sources(tmp_path):
    paths = [tmp_path / f'{position}.wav' for position in range(3)]
    for path in paths:
        sf.write(path, np.zeros(4800), 48000)
    return paths


@pytest.mark.parametrize('workers,providers,actual,expected', [
    (4, ['CUDAExecutionProvider', 'CPUExecutionProvider'], None, 4),
    (4, ['CPUExecutionProvider'], None, 2),
    (1, ['CUDAExecutionProvider'], None, 2),
    (4, ['CUDAExecutionProvider'], ['CPUExecutionProvider'], 2),
    (4, ['CUDAExecutionProvider'], ['CUDAExecutionProvider'], 4),
])
def test_prefetch_depth_tracks_scan_provider_without_loading_model(workers, providers, actual, expected):
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.audio_window_workers = workers
    runtime.providers = providers
    runtime._audio_session = None if actual is None else SimpleNamespace(get_providers=lambda: actual)
    prefetch = runtime.start_audio_prefetch([])
    try:
        assert prefetch.depth == expected
        if actual is None:
            assert runtime._audio_session is None
    finally:
        prefetch.close()


def test_explicit_prefetch_depth_overrides_gpu_policy(monkeypatch):
    monkeypatch.setenv('SFX_SCAN_AUDIO_PREFETCH_DEPTH', '16')
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.audio_window_workers = 4
    runtime.providers = ['CUDAExecutionProvider']
    prefetch = runtime.start_audio_prefetch([], depth=2)
    try:
        assert prefetch.depth == 2
    finally:
        prefetch.close()


@pytest.mark.parametrize('value,expected', [('8', 8), ('16', 16), ('0', 4), ('17', 4), ('bad', 4)])
def test_opt_in_prefetch_policy_is_bounded(monkeypatch, value, expected):
    monkeypatch.setenv('SFX_SCAN_AUDIO_PREFETCH_DEPTH', value)
    runtime = object.__new__(runtime_module.ClapRuntime)
    runtime.audio_window_workers = 4
    runtime.providers = ['CUDAExecutionProvider']
    prefetch = runtime.start_audio_prefetch([])
    try:
        assert prefetch.depth == expected
    finally:
        prefetch.close()


def test_sixteen_file_candidate_bounds_queue_and_preserves_order(tmp_path):
    paths = [tmp_path / f'{position}.wav' for position in range(20)]
    for path in paths:
        sf.write(path, np.zeros(48, dtype=np.float32), 48000)
    entered = threading.Barrier(17)
    release = threading.Event()
    started = []

    def load(path, check_cancel=None):
        started.append(path)
        if path in paths[:16]:
            entered.wait(timeout=5)
            assert release.wait(5)
        check_cancel()
        return np.array([int(path.stem)], dtype=np.float32), 48000

    prefetch = AudioPrefetch(paths, load, lambda: None, depth=16)
    try:
        entered.wait(timeout=5)
        assert len(prefetch.pending) == 16
        assert set(started) == set(paths[:16])
        release.set()
        for position, path in enumerate(paths):
            assert prefetch.take(path)[0].tolist() == [position]
            assert len(prefetch.pending) <= 16
    finally:
        release.set()
        prefetch.close()
    assert not any(thread.name.startswith('sfx-audio-prefetch') for thread in threading.enumerate())


@pytest.mark.parametrize('rate', [24000, 44100, 48000, 96000])
def test_runtime_prefetch_keeps_exact_samples_and_windows(tmp_path, rate):
    path = tmp_path / 'resample.wav'
    sf.write(path, np.random.default_rng(42).normal(0, .1, (rate // 4, 2)), rate)
    original, original_rate = audio.load_audio_mono(path)
    expected = list(audio.iter_model_windows(original, original_rate))
    runtime = object.__new__(runtime_module.ClapRuntime)
    prefetch = runtime.start_audio_prefetch([path])
    try:
        prepared, prepared_rate = prefetch.take(path)
        assert prepared_rate == original_rate
        np.testing.assert_array_equal(prepared, original)
        assert prefetch.depth == 2
        actual = list(audio.iter_model_windows(prepared, prepared_rate))
        assert len(actual) == len(expected)
        for actual_window, expected_window in zip(actual, expected):
            assert actual_window[:2] == expected_window[:2]
            np.testing.assert_array_equal(actual_window[2], expected_window[2])
    finally:
        prefetch.close()


def test_two_file_prefetch_is_bounded_and_keeps_order(tmp_path):
    paths = sources(tmp_path)
    entered = threading.Barrier(3)
    release = threading.Event()
    calls = []
    def load(path, **kwargs):
        calls.append(path)
        if path in paths[:2]:
            entered.wait(timeout=3)
            assert release.wait(3)
        return np.array([int(path.stem)]), 48000
    prefetch = AudioPrefetch(paths, load, lambda: None, depth=2)
    try:
        entered.wait(timeout=3)
        assert set(calls) == set(paths[:2])
        release.set()
        for position, path in enumerate(paths):
            assert prefetch.take(path)[0].tolist() == [position]
    finally:
        release.set()
        prefetch.close()
    assert not any(thread.name.startswith('sfx-audio-prefetch') for thread in threading.enumerate())


@pytest.mark.parametrize('rate', [24000, 44100, 48000, 96000])
@pytest.mark.parametrize('duration', [.25, 12])
def test_prefetch_resampling_keeps_every_model_window_bit_exact(tmp_path, monkeypatch, rate, duration):
    monkeypatch.setenv('SFX_SCAN_PREFETCH_RESAMPLE', '1')
    path = tmp_path / 'resample-ahead.wav'
    sf.write(path, np.random.default_rng(42).normal(0, .1, (int(rate * duration), 2)), rate)
    original, original_rate = audio.load_audio_mono(path)
    expected = list(audio.iter_model_windows(original, original_rate))
    runtime = object.__new__(runtime_module.ClapRuntime)
    prefetch = runtime.start_audio_prefetch([path])
    try:
        prepared, prepared_rate = prefetch.take(path)
        assert prepared_rate == 48000
        actual = list(audio.iter_model_windows(prepared, prepared_rate))
        assert len(actual) == len(expected)
        for actual_window, expected_window in zip(actual, expected):
            assert actual_window[:2] == expected_window[:2]
            np.testing.assert_array_equal(actual_window[2], expected_window[2])
    finally:
        prefetch.close()


def test_prefetch_resamples_on_background_thread(tmp_path, monkeypatch):
    monkeypatch.setenv('SFX_SCAN_PREFETCH_RESAMPLE', '1')
    path = sources(tmp_path)[0]
    threads = []
    original = audio.resample_audio

    def resample(*args):
        threads.append(threading.current_thread().name)
        return original(*args)

    monkeypatch.setattr(audio, 'resample_audio', resample)
    runtime = object.__new__(runtime_module.ClapRuntime)
    prefetch = runtime.start_audio_prefetch([path])
    try:
        assert prefetch.take(path)[1] == 48000
        assert threads and all(name.startswith('sfx-audio-prefetch') for name in threads)
    finally:
        prefetch.close()


@pytest.mark.parametrize('network,providers,expected_rate', [
    (False, ['CUDAExecutionProvider'], 48000),
    (True, ['CUDAExecutionProvider'], 24000),
    (False, ['CPUExecutionProvider'], 24000),
])
def test_automatic_resampling_only_enables_for_local_gpu_scans(tmp_path, monkeypatch, network, providers, expected_rate):
    from sfx_model_kit import gpu_components
    monkeypatch.delenv('SFX_SCAN_PREFETCH_RESAMPLE', raising=False)
    monkeypatch.setattr(gpu_components, 'network_sources', lambda paths: network, raising=False)
    path = tmp_path / 'auto.wav'
    sf.write(path, np.zeros(2400), 24000)
    engine = object.__new__(runtime_module.ClapRuntime)
    engine.audio_window_workers = 4
    engine.providers = providers
    prefetch = engine.start_audio_prefetch(iter([path]))
    try:
        assert prefetch.take(path)[1] == expected_rate
    finally:
        prefetch.close()


def test_prefetch_resampling_retains_original_when_output_exceeds_memory_budget(monkeypatch):
    waveform = SimpleNamespace(size=16 * 1024 * 1024)
    monkeypatch.setattr(runtime_module, 'load_audio_mono', lambda *args, **kwargs: (waveform, 24000))

    def rejected(*args):
        raise AssertionError('Oversized waveform must remain on the existing fallback path')

    monkeypatch.setattr(audio, 'resample_audio', rejected)
    assert runtime_module.ClapRuntime._load_resampled_audio('audio.wav', check_cancel=lambda: None) == (waveform, 24000)


@pytest.mark.parametrize('depth', [0, 17, True, 1.5])
def test_prefetch_rejects_unbounded_depth(depth):
    with pytest.raises(ValueError, match='depth'):
        AudioPrefetch([], None, lambda: None, depth=depth)


def test_four_file_prefetch_is_bounded_ordered_and_closed(tmp_path):
    paths = [tmp_path / f'{position}.wav' for position in range(9)]
    for path in paths:
        sf.write(path, np.zeros(480), 48000)
    entered = threading.Barrier(5)
    release = threading.Event()
    calls = []
    def load(path, **kwargs):
        calls.append(path)
        if path in paths[:4]:
            entered.wait(timeout=3)
            assert release.wait(3)
        return np.array([int(path.stem)]), 48000
    prefetch = AudioPrefetch(paths, load, lambda: None, depth=4)
    try:
        entered.wait(timeout=3)
        assert set(calls) == set(paths[:4])
        assert len(prefetch.pending) == 4
        release.set()
        for position, path in enumerate(paths):
            assert prefetch.take(path)[0].tolist() == [position]
            assert len(prefetch.pending) <= 4
    finally:
        release.set()
        prefetch.close()
    assert not any(thread.name.startswith('sfx-audio-prefetch') for thread in threading.enumerate())


def test_two_file_prefetch_failure_and_discard_keep_order(tmp_path):
    paths = sources(tmp_path)
    def load(path, **kwargs):
        if path == paths[0]:
            raise ValueError('bad audio')
        return np.array([int(path.stem)]), 48000
    prefetch = AudioPrefetch(paths, load, lambda: None, depth=2)
    try:
        with pytest.raises(ValueError, match='bad audio'):
            prefetch.take(paths[0])
        prefetch.discard(paths[0])
        prefetch.discard(paths[1])
        assert prefetch.take(paths[2])[0].tolist() == [2]
    finally:
        prefetch.close()


def test_prefetch_overlaps_next_file_without_changing_samples(tmp_path):
    paths = sources(tmp_path)
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def load(path, check_cancel=None):
        calls.append(path)
        if path == paths[1]:
            entered.set()
            assert release.wait(3)
        return np.arange(8, dtype=np.float32), 48000

    prefetch = AudioPrefetch(paths, load, lambda: None)
    try:
        wave, rate = prefetch.take(paths[0])
        assert entered.wait(3)
        assert np.array_equal(wave, np.arange(8, dtype=np.float32))
        assert rate == 48000
        assert calls == paths[:2]
    finally:
        release.set()
        prefetch.close()
    assert not any(thread.name.startswith('sfx-audio-prefetch') for thread in threading.enumerate())


@pytest.mark.parametrize('depth', [1, 2, 4])
def test_prefetch_failure_does_not_drop_next_file(tmp_path, depth):
    paths = sources(tmp_path)

    def load(path, check_cancel=None):
        if path == paths[0]:
            raise ValueError('bad audio')
        return np.ones(2), 48000

    prefetch = AudioPrefetch(paths, load, lambda: None, depth=depth)
    try:
        with pytest.raises(ValueError, match='bad audio'):
            prefetch.take(paths[0])
        assert prefetch.take(paths[1])[1] == 48000
    finally:
        prefetch.close()


@pytest.mark.parametrize('depth', [1, 2, 4, 16])
def test_modified_prefetched_source_is_rejected(tmp_path, depth):
    paths = sources(tmp_path)
    loaded = threading.Event()

    def load(path, check_cancel=None):
        loaded.set()
        return np.ones(2), 48000

    prefetch = AudioPrefetch(paths, load, lambda: None, depth=depth)
    try:
        assert loaded.wait(3)
        prefetch.future.result(timeout=3)
        with paths[0].open('ab') as stream:
            stream.write(b'changed')
        with pytest.raises(ValueError, match='changed'):
            prefetch.take(paths[0])
    finally:
        prefetch.close()


@pytest.mark.parametrize('depth', [1, 2, 4, 16])
def test_skipped_file_does_not_desynchronize_prefetch(tmp_path, depth):
    paths = sources(tmp_path)
    prefetch = AudioPrefetch(paths, lambda path, **kwargs: (np.ones(2), 48000), lambda: None, depth=depth)
    try:
        prefetch.discard(paths[0])
        assert prefetch.take(paths[1])[1] == 48000
        prefetch.discard(paths[1])
        assert prefetch.take(paths[2])[1] == 48000
    finally:
        prefetch.close()


@pytest.mark.parametrize('depth', [1, 2, 4, 16])
def test_close_cancels_cooperative_decode_and_joins_thread(tmp_path, depth):
    paths = sources(tmp_path)
    entered = threading.Event()

    def load(path, check_cancel=None):
        entered.set()
        while True:
            check_cancel()
            threading.Event().wait(.005)

    prefetch = AudioPrefetch(paths, load, lambda: None, depth=depth)
    assert entered.wait(3)
    prefetch.close()
    assert not any(thread.name.startswith('sfx-audio-prefetch') for thread in threading.enumerate())


def test_large_file_is_decoded_on_caller_thread(tmp_path):
    paths = sources(tmp_path)
    with paths[0].open('r+b') as stream:
        stream.truncate(65 * 1024 * 1024)
    callers = []

    def load(path, **kwargs):
        callers.append(threading.current_thread().name)
        return np.ones(2), 48000

    prefetch = AudioPrefetch(paths[:1], load, lambda: None)
    try:
        prefetch.take(paths[0])
        assert callers == [threading.current_thread().name]
    finally:
        prefetch.close()


def test_medium_duration_audio_is_prefetched_with_bounded_decoded_memory(tmp_path, monkeypatch):
    paths = sources(tmp_path)
    with paths[0].open('r+b') as stream:
        stream.truncate(25 * 1024 * 1024)
    monkeypatch.setattr(sf, 'info', lambda path: SimpleNamespace(duration=45, frames=45 * 96000, channels=2))
    callers = []
    def load(path, **kwargs):
        callers.append(threading.current_thread().name)
        return np.ones(2), 96000
    prefetch = AudioPrefetch(paths[:1], load, lambda: None)
    try:
        assert prefetch.take(paths[0])[1] == 96000
        assert len(callers) == 1 and callers[0].startswith('sfx-audio-prefetch')
    finally:
        prefetch.close()


@pytest.mark.parametrize('duration,frames,channels', [(121, 121 * 48000, 1), (60, 60 * 192000, 8)])
def test_duration_or_decode_budget_overflow_stays_synchronous(tmp_path, monkeypatch, duration, frames, channels):
    paths = sources(tmp_path)
    monkeypatch.setattr(sf, 'info', lambda path: SimpleNamespace(duration=duration, frames=frames, channels=channels))
    callers = []
    def load(path, **kwargs):
        callers.append(threading.current_thread().name)
        return np.ones(2), 48000
    prefetch = AudioPrefetch(paths[:1], load, lambda: None)
    try:
        prefetch.take(paths[0])
        assert callers == [threading.current_thread().name]
    finally:
        prefetch.close()


@pytest.mark.parametrize('outcome', ['normal', 'bad_file', 'cancel'])
def test_indexer_closes_prefetch_for_every_exit(harness, monkeypatch, outcome):
    events = []

    class Prefetch:
        def close(self):
            events.append('close')

        def discard(self, path):
            events.append('discard')

    def start(runtime, paths):
        runtime.scan_short_groups = False
        assert paths == [str(harness.audio)]
        events.append('start')
        return Prefetch()

    original = indexer.ClapRuntime.embed_audio

    def embed(runtime, path):
        if outcome == 'cancel':
            raise indexer.ScanInterrupted()
        if outcome == 'bad_file':
            raise ValueError('bad audio')
        return original(runtime, path)

    monkeypatch.setattr(indexer.ClapRuntime, 'start_audio_prefetch', start, raising=False)
    monkeypatch.setattr(indexer.ClapRuntime, 'embed_audio', embed)
    result = harness.run('prefetch-exit')
    assert events[0] == 'start' and events[-1] == 'close'
    assert events.count('close') == 1
    assert ('discard' in events) == (outcome == 'bad_file')
    assert result['state'] == ('paused' if outcome == 'cancel' else 'completed')

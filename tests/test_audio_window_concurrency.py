import threading
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit import runtime as module


def make_runtime(monkeypatch, workers=4, provider='CUDAExecutionProvider', fail=False, window_count=9):
    counters = {'active': 0, 'maximum': 0, 'produced': 0, 'calls': 0}
    lock = threading.Lock()
    barrier = threading.Barrier(workers) if workers > 1 and provider == 'CUDAExecutionProvider' else None

    def windows(*args, **kwargs):
        for position in range(window_count):
            counters['produced'] += 1
            yield float(position), float(position + 1), np.full(4, position, dtype=np.float32)

    def run(outputs, inputs):
        position = int(inputs['waveform'][0, 0])
        with lock:
            counters['active'] += 1
            counters['calls'] += 1
            counters['maximum'] = max(counters['maximum'], counters['active'])
        try:
            if barrier and position < workers:
                barrier.wait(timeout=3)
                assert counters['produced'] <= workers
            if fail and position == 0:
                raise ValueError('bad window')
            return [np.array([[position + 1, 1]], dtype=np.float32)]
        finally:
            with lock:
                counters['active'] -= 1

    monkeypatch.setattr(module, 'iter_model_windows', windows)
    runtime = object.__new__(module.ClapRuntime)
    runtime.audio_window_workers = workers
    runtime._audio_session = SimpleNamespace(run=run, get_providers=lambda: [provider])
    runtime._audio_parallel_warmed_session = runtime._audio_session
    return runtime, counters


def test_bounded_parallel_windows_keep_order_and_exact_normalization(monkeypatch):
    runtime, counters = make_runtime(monkeypatch)
    owner = threading.get_ident()
    def checkpoint():
        assert threading.get_ident() == owner
    runtime.background_checkpoint = checkpoint
    vectors, spans = runtime.embed_waveform_windows(np.ones(4), 48000)
    np.testing.assert_array_equal(vectors, module.normalize_rows(np.array([[position + 1, 1] for position in range(9)], dtype=np.float32)))
    assert spans == [(float(position), float(position + 1)) for position in range(9)]
    assert counters['maximum'] == 4
    assert counters['active'] == 0
    assert not any(thread.name.startswith('sfx-window') for thread in threading.enumerate())


@pytest.mark.parametrize('workers,provider', [(1, 'CUDAExecutionProvider'), (4, 'CPUExecutionProvider')])
def test_serial_default_and_cpu_do_not_parallelize(monkeypatch, workers, provider):
    runtime, counters = make_runtime(monkeypatch, workers, provider)
    runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['maximum'] == 1


def test_inference_failure_drains_workers_and_does_not_admit_more(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, fail=True)
    with pytest.raises(ValueError, match='bad window'):
        runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['produced'] == 4
    assert counters['active'] == 0
    assert not any(thread.name.startswith('sfx-window') for thread in threading.enumerate())


def test_cancel_before_admission_runs_no_inference(monkeypatch):
    runtime, counters = make_runtime(monkeypatch)
    def checkpoint():
        raise RuntimeError('cancelled')
    runtime.background_checkpoint = checkpoint
    with pytest.raises(RuntimeError, match='cancelled'):
        runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['calls'] == 0


def test_first_cuda_run_is_initialized_on_owner_before_concurrent_runs(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, workers=1)
    runtime.audio_window_workers = 4
    runtime._audio_parallel_warmed_session = None
    owner = threading.get_ident()
    original = runtime._audio_session.run
    calls = []
    def run(*args):
        calls.append(threading.get_ident())
        return original(*args)
    runtime._audio_session.run = run
    runtime.embed_waveform_windows(np.ones(4), 48000)
    assert calls[0] == owner
    assert any(identity != owner for identity in calls[1:])
    assert runtime._audio_parallel_warmed_session is runtime._audio_session


def test_cancellation_with_pending_runs_drains_all_workers(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, workers=1)
    runtime.audio_window_workers = 4
    admitted = threading.Event()
    release = threading.Event()
    original = runtime._audio_session.run
    def run(*args):
        admitted.set()
        assert release.wait(3)
        return original(*args)
    runtime._audio_session.run = run
    def checkpoint():
        if admitted.is_set():
            release.set()
            raise RuntimeError('cancelled')
    runtime.background_checkpoint = checkpoint
    with pytest.raises(RuntimeError, match='cancelled'):
        runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['active'] == 0
    assert not any(thread.name.startswith('sfx-window') for thread in threading.enumerate())


@pytest.mark.parametrize('value', [0, 17, True, 1.5])
def test_reject_invalid_worker_limit(value):
    with pytest.raises(ValueError, match='audio_window_workers'):
        module.ClapRuntime(audio_window_workers=value)


@pytest.mark.parametrize('workers', [8, 16])
def test_high_gpu_worker_limit_is_accepted_before_model_validation(monkeypatch, workers):
    def resolve(root):
        raise LookupError('model resolution reached')
    monkeypatch.setattr(module, 'resolve_model_root', resolve)
    with pytest.raises(LookupError, match='model resolution reached'):
        module.ClapRuntime(audio_window_workers=workers)


def test_sixteen_workers_keep_order_bounds_and_exact_results(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, workers=16, window_count=33)
    vectors, spans = runtime.embed_waveform_windows(np.ones(4), 48000)
    np.testing.assert_array_equal(vectors, module.normalize_rows(np.array([[position + 1, 1] for position in range(33)], dtype=np.float32)))
    assert spans == [(float(position), float(position + 1)) for position in range(33)]
    assert counters['maximum'] == 16
    assert counters['active'] == 0
    assert not any(thread.name.startswith('sfx-window') for thread in threading.enumerate())


def test_sixteen_worker_failure_drains_pending_inference(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, workers=16, fail=True, window_count=33)
    with pytest.raises(ValueError, match='bad window'):
        runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['produced'] == 16
    assert counters['active'] == 0
    assert not any(thread.name.startswith('sfx-window') for thread in threading.enumerate())


def test_pending_windows_are_bounded_while_first_window_is_blocked(monkeypatch):
    runtime, counters = make_runtime(monkeypatch, workers=1)
    runtime.audio_window_workers = 4
    entered = threading.Event()
    release = threading.Event()
    original = runtime._audio_session.run
    def run(*args):
        entered.set()
        assert release.wait(3)
        return original(*args)
    runtime._audio_session.run = run
    def checkpoint():
        if entered.is_set() and counters['produced'] == 4:
            release.set()
    runtime.background_checkpoint = checkpoint
    runtime.embed_waveform_windows(np.ones(4), 48000)
    assert counters['maximum'] <= 4

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from scripts.benchmark_rolling_windows import embed_rolling_windows


def test_replenishes_after_fast_completion_and_preserves_order():
    replenished = threading.Event()
    class Session:
        def run(self, names, feed):
            value = int(feed['waveform'][0, 0])
            if value == 1:
                assert replenished.wait(3)
            elif value == 3:
                replenished.set()
            return [np.asarray([[value + 1, 1]], dtype=np.float32)]
    runtime = SimpleNamespace(audio_session=Session())
    windows = iter((value, value + 1, np.array([value], dtype=np.float32)) for value in range(5))
    values, spans = embed_rolling_windows(runtime, windows, 2)
    expected = np.asarray([[value + 1, 1] for value in range(5)], dtype=np.float32)
    expected /= np.linalg.norm(expected, axis=1, keepdims=True)
    np.testing.assert_array_equal(values, expected)
    assert spans == [(value, value + 1) for value in range(5)]


def test_empty_iterator_does_not_run_inference():
    class Session:
        def run(self, names, feed):
            raise AssertionError('No windows')
    runtime = SimpleNamespace(audio_session=Session())
    values, spans = embed_rolling_windows(runtime, iter(()), 4)
    assert not values.size and spans == []


def test_cancellation_joins_running_inference():
    entered = threading.Event()
    finished = threading.Event()
    class Session:
        def run(self, names, feed):
            entered.set()
            time.sleep(.06)
            finished.set()
            return [np.ones((1, 2), dtype=np.float32)]
    session = Session()
    def checkpoint():
        if entered.is_set():
            raise RuntimeError('cancelled')
    runtime = SimpleNamespace(audio_session=session, _audio_parallel_warmed_session=session, background_checkpoint=checkpoint)
    windows = iter((value, value + 1, np.array([value], dtype=np.float32)) for value in range(100))
    with pytest.raises(RuntimeError, match='cancelled'):
        embed_rolling_windows(runtime, windows, 2)
    assert finished.is_set()
    assert not any(thread.name.startswith('sfx-rolling-benchmark') for thread in threading.enumerate())

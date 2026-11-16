import threading

import numpy as np
import pytest

from scripts.unrolled_audio_graph import unroll_model, WindowGraphOwner, embed_unrolled_windows
from tests.test_audio_batch_pilot import toy_model


def test_unroll_preserves_every_original_initializer_and_model():
    import onnxruntime as ort
    original = toy_model()
    before = original.SerializeToString()
    graph = unroll_model(original, 4, sample_count=4, embedding_size=4)
    assert original.SerializeToString() == before
    assert [value.SerializeToString() for value in graph.graph.initializer] == [value.SerializeToString() for value in original.graph.initializer]
    outputs = [name for node in graph.graph.node for name in node.output]
    assert len(outputs) == len(set(outputs))
    values = np.arange(16, dtype=np.float32).reshape(4, 4)
    actual = ort.InferenceSession(graph.SerializeToString(), providers=['CPUExecutionProvider']).run(None, {'waveform': values})[0]
    np.testing.assert_array_equal(actual, values + np.arange(4, dtype=np.float32))


@pytest.mark.parametrize('count', [0, 1, 3, 16, True])
def test_unroll_rejects_unsupported_branch_count(count):
    with pytest.raises(ValueError):
        unroll_model(toy_model(), count, sample_count=4, embedding_size=4)


def test_owner_initializes_runs_and_closes_on_same_thread():
    calls = []

    class Engine:
        def infer(self, values):
            calls.append(('run', threading.get_ident()))
            return values.copy()

        def close(self):
            calls.append(('close', threading.get_ident()))

    def factory():
        calls.append(('init', threading.get_ident()))
        return Engine()

    owner = WindowGraphOwner(factory)
    values = np.zeros((2, 480000), np.float32)
    np.testing.assert_array_equal(owner.run(values), values)
    owner.close()
    owner.close()
    assert [name for name, thread in calls] == ['init', 'run', 'close']
    assert len({thread for name, thread in calls}) == 1
    assert calls[0][1] != threading.get_ident()
    with pytest.raises(RuntimeError):
        owner.run(values)


def test_window_routing_uses_complete_batches_and_single_tail_without_padding():
    from types import SimpleNamespace
    calls = []

    def run(size):
        def infer(values):
            calls.append((size, values[:, 0].tolist()))
            return np.repeat(values[:, :1], 512, axis=1)
        return infer

    def single(names, feed):
        return [run(1)(feed['waveform'])]

    runtime = SimpleNamespace(audio_session=SimpleNamespace(run=single), background_checkpoint=lambda: None)
    windows = iter((index, index + 10, np.full(480000, index + 1, np.float32)) for index in range(7))
    vectors, spans = embed_unrolled_windows(runtime, windows, {2: SimpleNamespace(run=run(2)), 4: SimpleNamespace(run=run(4))})
    assert [size for size, values in calls] == [4, 2, 1]
    assert [value for size, values in calls for value in values] == list(range(1, 8))
    assert spans == [(index, index + 10) for index in range(7)]
    assert vectors.shape == (7, 512)
    from sfx_model_kit.runtime import normalize_rows
    expected = normalize_rows(np.repeat(np.arange(1, 8, dtype=np.float32)[:, None], 512, axis=1))
    np.testing.assert_array_equal(vectors.view(np.uint32), expected.view(np.uint32))


def test_empty_window_iterator_does_not_infer():
    from types import SimpleNamespace
    runtime = SimpleNamespace(background_checkpoint=lambda: None)
    vectors, spans = embed_unrolled_windows(runtime, iter([]), {})
    assert vectors.size == 0 and spans == []


def test_cancel_drains_running_work_before_reentry():
    started = threading.Event()
    finished = threading.Event()
    armed = [True]

    class Engine:
        def infer(self, values):
            started.set()
            threading.Event().wait(.08)
            finished.set()
            return values.copy()

        def close(self):
            assert finished.is_set()

    def checkpoint():
        if armed[0] and started.is_set():
            raise RuntimeError('Cancelled')

    owner = WindowGraphOwner(Engine, checkpoint)
    try:
        values = np.zeros((2, 480000), np.float32)
        with pytest.raises(RuntimeError, match='Cancelled'):
            owner.run(values)
        assert finished.is_set()
        armed[0] = False
        np.testing.assert_array_equal(owner.run(values), values)
    finally:
        owner.close()

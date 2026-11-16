import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from scripts.benchmark_audio_binding import BoundAudioInference


class Binding:
    def bind_cpu_input(self, name, values):
        assert name == 'waveform'
        self.input = values

    def bind_output(self, name, **kwargs):
        assert name == 'audio_embedding'
        assert kwargs['device_type'] == 'cpu'
        assert kwargs['shape'] == (1, 512)
        self.pointer = kwargs['buffer_ptr']


class Session:
    def __init__(self, barrier=None):
        self.bindings = []
        self.barrier = barrier

    def io_binding(self):
        binding = Binding()
        self.bindings.append(binding)
        return binding

    def run_with_iobinding(self, binding):
        import ctypes
        if self.barrier is not None:
            self.barrier.wait(timeout=3)
        output = np.ctypeslib.as_array((ctypes.c_float * 512).from_address(binding.pointer))
        output.fill(binding.input[0, 0])


def test_reuses_binding_but_returns_independent_outputs():
    session = Session()
    infer = BoundAudioInference(session)
    first = infer(np.ones((1, 480000), dtype=np.float32))
    second = infer(np.full((1, 480000), 2, dtype=np.float32))
    assert len(session.bindings) == 1
    np.testing.assert_array_equal(first, np.ones((1, 512), dtype=np.float32))
    np.testing.assert_array_equal(second, np.full((1, 512), 2, dtype=np.float32))
    assert not np.shares_memory(first, second)


def test_concurrent_calls_have_independent_bindings_and_buffers():
    session = Session(threading.Barrier(2))
    infer = BoundAudioInference(session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(infer, np.full((1, 480000), value, dtype=np.float32)) for value in (3, 4)]
        results = [future.result() for future in futures]
    assert len(session.bindings) == 2
    assert len({binding.pointer for binding in session.bindings}) == 2
    for result, value in zip(results, (3, 4)):
        np.testing.assert_array_equal(result, np.full((1, 512), value, dtype=np.float32))

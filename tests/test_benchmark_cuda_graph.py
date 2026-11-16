from concurrent.futures import ThreadPoolExecutor
import threading
import time

import numpy as np
import pytest

from scripts.benchmark_cuda_graph import SerializedGraphRun


class Device:
    def update_inplace(self, values):
        self.values = values.copy()


class Binding:
    def __init__(self):
        self.result = np.zeros((1, 512), np.float32)

    def copy_outputs_to_cpu(self):
        return [self.result.copy()]


class Session:
    def __init__(self, device, binding):
        self.device = device
        self.binding = binding
        self.running = 0
        self.peak = 0
        self.thread_ids = set()

    def get_providers(self):
        return ['CUDAExecutionProvider']

    def run_with_iobinding(self, binding):
        self.thread_ids.add(threading.get_ident())
        self.running += 1
        self.peak = max(self.peak, self.running)
        time.sleep(.003)
        binding.result.fill(self.device.values[0, 0])
        self.running -= 1


def test_parallel_callers_are_serialized_and_keep_independent_results():
    device, binding = Device(), Binding()
    session = Session(device, binding)
    runner = SerializedGraphRun(session, device, binding)
    def run(position):
        return runner.run(['audio_embedding'], {'waveform': np.full((1, 480000), position, np.float32)})[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, range(16)))
    runner.close()
    assert session.peak == 1
    assert len(session.thread_ids) == 1
    for position, result in enumerate(results):
        np.testing.assert_array_equal(result, np.full((1, 512), position, np.float32))


@pytest.mark.parametrize('waveform', [np.zeros((480000,), np.float32), np.zeros((1, 480000), np.float64)])
def test_rejects_unsupported_input(waveform):
    device, binding = Device(), Binding()
    runner = SerializedGraphRun(Session(device, binding), device, binding)
    with pytest.raises(ValueError):
        runner.run(['audio_embedding'], {'waveform': waveform})
    runner.close()


def test_checks_cancellation_after_waiting_for_lock():
    device, binding = Device(), Binding()
    checked = []
    def checkpoint():
        checked.append(True)
        if len(checked) == 2:
            raise RuntimeError('cancelled')
    runner = SerializedGraphRun(Session(device, binding), device, binding, checkpoint)
    with pytest.raises(RuntimeError, match='cancelled'):
        runner.run(['audio_embedding'], {'waveform': np.zeros((1, 480000), np.float32)})
    runner.close()
    assert len(checked) == 2


def test_sharded_graph_keeps_separate_owners_and_every_result():
    from scripts.benchmark_cuda_graph import ShardedGraphRun
    sessions, runners = [], []
    for position in range(2):
        device, binding = Device(), Binding()
        session = Session(device, binding)
        sessions.append(session)
        runners.append(SerializedGraphRun(session, device, binding))
    sharded = ShardedGraphRun(runners)
    def run(position):
        return sharded.run(['audio_embedding'], {'waveform': np.full((1, 480000), position, np.float32)})[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, range(16)))
    sharded.close()
    for position, result in enumerate(results):
        np.testing.assert_array_equal(result, np.full((1, 512), position, np.float32))
    assert all(session.peak == 1 and len(session.thread_ids) == 1 for session in sessions)
    assert len(set.union(*(session.thread_ids for session in sessions))) == 2

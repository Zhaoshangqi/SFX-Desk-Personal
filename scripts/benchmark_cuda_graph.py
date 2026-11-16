from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import threading

import numpy as np
import onnxruntime as ort


class SerializedGraphRun:
    def __init__(self, session, device_input, binding, checkpoint=lambda: None):
        self.session = session
        self.device_input = device_input
        self.binding = binding
        self.checkpoint = checkpoint
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='sfx-graph-owner')

    def get_providers(self):
        return self.session.get_providers()

    def run(self, output_names, input_feed):
        if output_names != ['audio_embedding'] or set(input_feed) != {'waveform'}:
            raise ValueError('Only fixed audio model requests are supported')
        waveform = input_feed['waveform']
        if waveform.shape != (1, 480000) or waveform.dtype != np.float32:
            raise ValueError('Expected float32 waveform[1,480000]')
        self.checkpoint()
        future = self.executor.submit(self._infer, waveform)
        try:
            while True:
                try:
                    return future.result(timeout=.05)
                except TimeoutError:
                    if future.done():
                        return future.result()
                    self.checkpoint()
        except BaseException:
            future.cancel()
            if not future.cancelled():
                try:
                    future.result()
                except Exception:
                    pass
            raise

    def _infer(self, waveform):
        with self.lock:
            self.checkpoint()
            self.device_input.update_inplace(np.ascontiguousarray(waveform))
            self.session.run_with_iobinding(self.binding)
            return self.binding.copy_outputs_to_cpu()

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)


class ShardedGraphRun:
    def __init__(self, runners):
        if not runners:
            raise ValueError('At least one graph runner is required')
        self.runners = runners
        self.position = 0
        self.lock = threading.Lock()

    def get_providers(self):
        return self.runners[0].get_providers()

    def run(self, output_names, input_feed):
        with self.lock:
            runner = self.runners[self.position % len(self.runners)]
            self.position += 1
        return runner.run(output_names, input_feed)

    def close(self):
        for runner in self.runners:
            runner.close()


def create_reference_graph(runtime, artifact):
    accepted = runtime.audio_session
    assert accepted.optimized
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = runtime.session_options.intra_op_num_threads
    settings.log_severity_level = 3
    session = ort.InferenceSession(str(Path(artifact)), sess_options=settings,
                                   providers=['CUDAExecutionProvider', 'CPUExecutionProvider'],
                                   provider_options=[{'use_tf32': '0', 'enable_cuda_graph': '1'}, {}])
    assert 'CUDAExecutionProvider' in session.get_providers()
    device_input = ort.OrtValue.ortvalue_from_numpy(np.zeros((1, 480000), np.float32), 'cuda', 0)
    device_output = ort.OrtValue.ortvalue_from_shape_and_type((1, 512), np.float32, 'cuda', 0)
    binding = session.io_binding()
    binding.bind_ortvalue_input('waveform', device_input)
    binding.bind_ortvalue_output('audio_embedding', device_output)
    runner = SerializedGraphRun(session, device_input, binding, getattr(runtime, 'audio_check_cancel', lambda: None))
    runner.device_output = device_output
    generator = np.random.default_rng(20261008)
    try:
        for waveform in (np.zeros((1, 480000), np.float32), generator.uniform(-.2, .2, (1, 480000)).astype(np.float32)):
            feed = {'waveform': waveform}
            expected = accepted.run(['audio_embedding'], feed)[0]
            actual = runner.run(['audio_embedding'], feed)[0]
            np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))
    except BaseException:
        runner.close()
        raise
    return runner


def attach_serialized_graph(runtime, artifact, shards=1):
    if shards not in (1, 2, 4):
        raise ValueError('Graph shard count must be 1, 2 or 4')
    runners = []
    try:
        for position in range(shards):
            runners.append(create_reference_graph(runtime, artifact))
    except BaseException:
        for runner in runners:
            runner.close()
        raise
    runner = runners[0] if shards == 1 else ShardedGraphRun(runners)
    runtime.audio_session.candidate = runner
    return runner

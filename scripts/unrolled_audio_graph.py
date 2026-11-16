import copy
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from itertools import islice
import threading

import numpy as np


def unroll_model(original, branches, sample_count=480000, embedding_size=512):
    import onnx
    from onnx import helper, TensorProto
    if type(branches) is not int or branches not in (2, 4):
        raise ValueError('Only two/four independent branches are supported')
    if len(original.graph.input) != 1 or len(original.graph.output) != 1:
        raise ValueError('Expected one input and output')
    if original.graph.sparse_initializer or any(attribute.type in (5, 10) for node in original.graph.node for attribute in node.attribute):
        raise ValueError('Sparse initializers and nested graphs are unsupported')
    for value, expected in zip([original.graph.input[0], original.graph.output[0]], ([1, sample_count], [1, embedding_size])):
        if [dimension.dim_value for dimension in value.type.tensor_type.shape.dim] != expected:
            raise ValueError('Unexpected original shape')
    derived = copy.deepcopy(original)
    derived.graph.ClearField('node')
    derived.graph.ClearField('value_info')
    immutable = {value.name for value in original.graph.initializer}
    input_name, output_name = original.graph.input[0].name, original.graph.output[0].name
    slices = [f'unrolled_{branch}/{input_name}' for branch in range(branches)]
    results = [f'unrolled_{branch}/{output_name}' for branch in range(branches)]
    derived.graph.node.append(helper.make_node('Split', [input_name], slices, axis=0, num_outputs=branches))
    for branch in range(branches):
        prefix = f'unrolled_{branch}/'
        def rename(name):
            return name if not name or name in immutable else prefix + name
        for position, node in enumerate(original.graph.node):
            cloned = copy.deepcopy(node)
            cloned.name = prefix + (node.name or f'node_{position}')
            for position, name in enumerate(node.input):
                cloned.input[position] = rename(name)
            for position, name in enumerate(node.output):
                cloned.output[position] = rename(name)
            derived.graph.node.append(cloned)
        for value in list(original.graph.value_info) + list(original.graph.input) + list(original.graph.output):
            if value.name not in immutable:
                cloned = copy.deepcopy(value)
                cloned.name = rename(value.name)
                derived.graph.value_info.append(cloned)
    derived.graph.node.append(helper.make_node('Concat', results, [output_name], axis=0))
    derived.graph.input[0].CopyFrom(helper.make_tensor_value_info(input_name, TensorProto.FLOAT, [branches, sample_count]))
    derived.graph.output[0].CopyFrom(helper.make_tensor_value_info(output_name, TensorProto.FLOAT, [branches, embedding_size]))
    onnx.checker.check_model(derived)
    return derived


class WindowGraphOwner:
    def __init__(self, factory, checkpoint=None):
        self.checkpoint = checkpoint or (lambda: None)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='sfx-unrolled-owner')
        self.lock = threading.Lock()
        self.closed = False
        try:
            self.engine = self.executor.submit(factory).result()
        except BaseException:
            self.executor.shutdown(wait=True, cancel_futures=True)
            raise

    def run(self, values):
        with self.lock:
            if self.closed:
                raise RuntimeError('Execution owner is closed')
            self.checkpoint()
            future = self.executor.submit(self.engine.infer, values)
            try:
                while True:
                    self.checkpoint()
                    try:
                        result = future.result(timeout=0.05)
                        self.checkpoint()
                        return result
                    except TimeoutError:
                        if future.done():
                            raise
            except BaseException:
                future.cancel()
                try:
                    future.result()
                except BaseException:
                    pass
                raise

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.executor.submit(self.engine.close).result()
                self.engine = None
            finally:
                self.executor.shutdown(wait=True, cancel_futures=True)


class CudaWindowEngine:
    def __init__(self, path, branches, captured=True):
        import onnxruntime as ort
        self.branches = branches
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), sess_options=settings, providers=[('CUDAExecutionProvider', {'use_tf32': '0', 'enable_cuda_graph': str(int(captured))}), 'CPUExecutionProvider'])
        if self.session.get_providers()[0] != 'CUDAExecutionProvider':
            raise RuntimeError('CUDA execution provider is unavailable')
        self.device_input = ort.OrtValue.ortvalue_from_numpy(np.zeros((branches, 480000), np.float32), 'cuda', 0)
        self.device_output = ort.OrtValue.ortvalue_from_shape_and_type((branches, 512), np.float32, 'cuda', 0)
        self.binding = self.session.io_binding()
        self.binding.bind_ortvalue_input('waveform', self.device_input)
        self.binding.bind_ortvalue_output('audio_embedding', self.device_output)

    def infer(self, values):
        if values.dtype != np.float32 or values.shape != (self.branches, 480000):
            raise ValueError('Unexpected window batch shape or dtype')
        self.device_input.update_inplace(np.ascontiguousarray(values))
        self.session.run_with_iobinding(self.binding)
        return self.binding.copy_outputs_to_cpu()[0]

    def close(self):
        self.binding = None
        self.device_input = None
        self.device_output = None
        self.session = None


def embed_unrolled_windows(runtime, windows, owners):
    from sfx_model_kit.runtime import normalize_rows
    checkpoint = getattr(runtime, 'background_checkpoint', None) or (lambda: None)
    vectors, spans = [], []
    largest = max(owners, default=1)
    while True:
        checkpoint()
        batch = list(islice(windows, largest))
        if not batch:
            break
        offset = 0
        while offset < len(batch):
            checkpoint()
            remaining = len(batch) - offset
            size = max((count for count in owners if count <= remaining), default=1)
            selected = batch[offset:offset + size]
            values = np.stack([window[2] for window in selected]).astype(np.float32, copy=False)
            if size in owners:
                result = owners[size].run(values)
            else:
                result = runtime.audio_session.run(['audio_embedding'], {'waveform': values})[0]
            checkpoint()
            vectors.extend(result)
            spans.extend((window[0], window[1]) for window in selected)
            offset += size
    return normalize_rows(np.asarray(vectors, np.float32)), spans

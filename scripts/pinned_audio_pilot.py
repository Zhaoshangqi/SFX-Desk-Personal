import argparse
from concurrent.futures import ThreadPoolExecutor
import gc
import json
from pathlib import Path
import time

import numpy as np

from scripts.audio_batch_pilot import compare_vectors, digest, ensure_idle, FAST_ROOT, ORIGINAL, SOURCE


def validate_windows(values):
    if not isinstance(values, np.ndarray) or values.dtype != np.float32 or values.ndim != 2 or values.shape[1] != 480000 or not len(values) or not np.isfinite(values).all():
        raise ValueError('Expected nonempty finite float32 full audio windows [N,480000]')
    return values


class PinnedAudioInference:
    def __init__(self, model):
        import onnxruntime as ort
        import torch
        self.torch = torch
        self.compute = torch.cuda.Stream()
        self.upload = torch.cuda.Stream()
        self.download = torch.cuda.Stream()
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.log_severity_level = 3
        self.session = ort.InferenceSession(str(model), sess_options=settings,
                                            providers=['CUDAExecutionProvider', 'CPUExecutionProvider'],
                                            provider_options=[{'use_tf32': '0', 'user_compute_stream': str(self.compute.cuda_stream)}, {}])
        if 'CUDAExecutionProvider' not in self.session.get_providers():
            raise RuntimeError('CUDA provider not active')
        self.options = ort.RunOptions()
        self.options.add_run_config_entry('disable_synchronize_execution_providers', '0')
        self.slots = []
        for index in range(2):
            host_input = torch.empty((1, 480000), dtype=torch.float32, pin_memory=True)
            host_output = torch.empty((1, 512), dtype=torch.float32, pin_memory=True)
            device_input = torch.empty_like(host_input, device='cuda')
            device_output = torch.empty_like(host_output, device='cuda')
            binding = self.session.io_binding()
            binding.bind_input('waveform', 'cuda', 0, np.float32, (1, 480000), device_input.data_ptr())
            binding.bind_output('audio_embedding', 'cuda', 0, np.float32, (1, 512), device_output.data_ptr())
            self.slots.append({'host_input': host_input, 'host_output': host_output,
                               'device_input': device_input, 'device_output': device_output, 'binding': binding,
                               'ready': torch.cuda.Event(), 'computed': torch.cuda.Event(), 'copied': torch.cuda.Event()})
        torch.cuda.synchronize()

    def close(self):
        if self.session is None:
            return
        self.compute.synchronize()
        self.upload.synchronize()
        self.download.synchronize()
        self.slots.clear()
        self.session = None
        gc.collect()
        self.torch.cuda.synchronize()
        self.compute = None
        self.upload = None
        self.download = None

    def __call__(self, values, checkpoint=lambda: None):
        if self.session is None:
            raise RuntimeError('Pinned inference already closed')
        validate_windows(values)
        torch = self.torch
        outputs = np.empty((len(values), 512), np.float32)
        pending = [None, None]

        def upload(slot, position, after_compute=False):
            if after_compute:
                slot['ready'].synchronize()
            np.copyto(slot['host_input'].numpy()[0], values[position])
            with torch.cuda.stream(self.upload):
                if after_compute:
                    self.upload.wait_event(slot['computed'])
                slot['device_input'].copy_(slot['host_input'], non_blocking=True)
                slot['ready'].record(self.upload)

        try:
            for index in range(min(2, len(values))):
                upload(self.slots[index], index)
            for position in range(len(values)):
                checkpoint()
                index = position % 2
                slot = self.slots[index]
                if pending[index] is not None:
                    slot['copied'].synchronize()
                    outputs[pending[index]] = slot['host_output'].numpy()[0]
                self.compute.wait_event(slot['ready'])
                self.session.run_with_iobinding(slot['binding'], self.options)
                slot['computed'].record(self.compute)
                with torch.cuda.stream(self.download):
                    self.download.wait_event(slot['computed'])
                    slot['host_output'].copy_(slot['device_output'], non_blocking=True)
                    slot['copied'].record(self.download)
                pending[index] = position
                if position + 2 < len(values):
                    upload(slot, position + 2, True)
            for index, position in enumerate(pending):
                if position is not None:
                    self.slots[index]['copied'].synchronize()
                    outputs[position] = self.slots[index]['host_output'].numpy()[0]
        finally:
            self.compute.synchronize()
            self.upload.synchronize()
            self.download.synchronize()
        return outputs


def main(root, source, file_count, baseline_workers=1):
    import torch
    import onnxruntime as ort
    from sfx_model_kit.audio import iter_model_windows, load_audio_mono
    from sfx_model_kit.gpu_components import prepare_audio_gpu
    ensure_idle()
    prepare_audio_gpu(['CUDAExecutionProvider'])
    manifest = json.loads((FAST_ROOT / 'manifest.json').read_text(encoding='utf-8'))
    if ort.__version__ != manifest['runtime'] or digest(ORIGINAL) != manifest['source_sha256'] or digest(FAST_ROOT / 'audio.onnx') != manifest['artifact_sha256']:
        raise ValueError('Accepted graph binding changed')
    files = sorted(source.glob('*.wav'))[:file_count]
    if file_count < 1 or len(files) != file_count:
        raise ValueError('Not enough source files')
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    generator = np.random.default_rng(20261009)
    impulse = np.zeros(480000, np.float32)
    impulse[[0, 512, 479999]] = [.2, -.2, .1]
    windows = [np.zeros(480000, np.float32), np.full(480000, -0., np.float32), impulse, generator.uniform(-.2, .2, 480000).astype(np.float32)]
    for path in files:
        waveform, rate = load_audio_mono(path)
        windows.extend(window for start, end, window in iter_model_windows(waveform, rate))
    inputs = np.ascontiguousarray(windows, dtype=np.float32)
    root.mkdir(parents=True, exist_ok=False)
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 2
    settings.log_severity_level = 3
    baseline = ort.InferenceSession(str(FAST_ROOT / 'audio.onnx'), sess_options=settings,
                                   providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], provider_options=[{'use_tf32': '0'}, {}])
    executor = ThreadPoolExecutor(max_workers=baseline_workers) if baseline_workers > 1 else None

    def single(window):
        return baseline.run(['audio_embedding'], {'waveform': window[None, :]})[0]

    def plain(values):
        return np.concatenate(list(executor.map(single, values)) if executor else [single(window) for window in values])

    reference = plain(inputs)
    original = ort.InferenceSession(str(ORIGINAL), sess_options=settings,
                                   providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], provider_options=[{'use_tf32': '0'}, {}])
    expected = np.concatenate([original.run(['audio_embedding'], {'waveform': window[None, :]})[0] for window in inputs])
    original_parity = compare_vectors(expected, reference)
    if not original_parity['raw_bit_exact']:
        raise ValueError('Accepted graph/reference differs from original in this runtime environment')
    del original
    started = time.perf_counter()
    candidate = PinnedAudioInference(FAST_ROOT / 'audio.onnx')
    load_seconds = time.perf_counter() - started
    actual = candidate(inputs)
    parity = compare_vectors(reference, actual)
    reversed_parity = compare_vectors(reference[::-1].copy(), candidate(np.ascontiguousarray(inputs[::-1])))
    report = {'scope': 'Warm unchanged-graph pinned double-buffer/stream pilot; includes CPU staging and transfers, excludes decoding/model initialization; not ingestion throughput',
              'provider_sync_enabled': True, 'async_provider_variant_rejected': 'Earlier isolated async-provider runs aborted on native ORT session teardown; no production deployment',
              'runtime': ort.__version__, 'torch': torch.__version__, 'files': len(files), 'real_windows': len(inputs) - 4,
              'baseline_workers': baseline_workers, 'original_parity': original_parity,
              'load_seconds': load_seconds, 'normal': parity, 'reversed': reversed_parity, 'timings': []}
    if parity['raw_bit_exact'] and reversed_parity['raw_bit_exact']:
        calls = [0]

        def cancel():
            calls[0] += 1
            if calls[0] == 7:
                raise InterruptedError('Isolated cancellation probe')

        try:
            candidate(inputs, cancel)
        except InterruptedError:
            report['cancel_drained'] = True
        else:
            raise AssertionError('Cancellation probe did not stop')
        report['after_cancel'] = compare_vectors(reference, candidate(inputs))
        if not report['after_cancel']['raw_bit_exact']:
            raise AssertionError('Cancellation contaminated subsequent inference')
        for mode, infer in [('plain', plain), ('pinned', candidate), ('pinned', candidate), ('plain', plain),
                            ('pinned', candidate), ('plain', plain), ('plain', plain), ('pinned', candidate)]:
            ensure_idle()
            started = time.perf_counter()
            for repeat in range(3):
                result = infer(inputs)
            elapsed = time.perf_counter() - started
            np.testing.assert_array_equal(result.view('u4'), reference.view('u4'))
            report['timings'].append({'mode': mode, 'seconds': elapsed, 'windows': len(inputs) * 3})
    report['source_signatures_unchanged'] = signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report['models_unchanged'] = digest(ORIGINAL) == manifest['source_sha256'] and digest(FAST_ROOT / 'audio.onnx') == manifest['artifact_sha256']
    if not report['source_signatures_unchanged'] or not report['models_unchanged']:
        raise ValueError('Source/model changed')
    if executor:
        executor.shutdown(wait=True)
    (root / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    candidate.close()
    baseline = None
    gc.collect()
    report['resources_explicitly_closed'] = True
    (root / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--files', type=int, default=10)
    parser.add_argument('--baseline-workers', type=int, choices=(1, 4, 16), default=1)
    options = parser.parse_args()
    main(options.root, options.source, options.files, options.baseline_workers)

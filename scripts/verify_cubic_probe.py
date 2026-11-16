import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import numpy as np
import onnxruntime as ort

from sfx_model_kit.audio import iter_model_windows, load_audio_mono
from sfx_model_kit.gpu_components import prepare_audio_gpu


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('probe', type=Path)
    parser.add_argument('--source', type=Path, default=Path('F:/SFX-Scan-Isolated-QA/local-audio-1790734927973304700/audio'))
    parser.add_argument('--files', type=int, default=10)
    options = parser.parse_args()
    with sqlite3.connect(Path('F:/SFX-Desk-Personal/data/app.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling')").fetchone()
    root = options.probe
    preparation = json.loads((root / 'preparation.json').read_text())
    original = Path(preparation['source'])
    assert hashlib.sha256(original.read_bytes()).hexdigest() == preparation['original_sha256']
    prepare_audio_gpu(['CUDAExecutionProvider'])

    def session(path, profile=False):
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.log_severity_level = 3
        settings.enable_profiling = profile
        settings.profile_file_prefix = str(root / ('profile-' + path.stem))
        return ort.InferenceSession(str(path), sess_options=settings, providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], provider_options=[{'use_tf32': '0'}, {}])

    native, gather = session(root / 'native.onnx', True), session(root / 'gather.onnx', True)
    generator = np.random.default_rng(42)
    samples = [generator.normal(size=(1, 1, 1001, 64)).astype(np.float32) for _ in range(20)]
    samples += [np.zeros((1, 1, 1001, 64), np.float32), np.full((1, 1, 1001, 64), -0., np.float32), generator.uniform(-100, 50, (1, 1, 1001, 64)).astype(np.float32)]
    for values in samples:
        expected = native.run(None, {'transpose_4': values})[0]
        actual = gather.run(None, {'transpose_4': values})[0]
        np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))
    timings = []
    for name, engine in [('native', native), ('gather', gather), ('gather', gather), ('native', native)]:
        started = time.perf_counter()
        for repeat in range(3):
            for values in samples:
                engine.run(None, {'transpose_4': values})
        elapsed = time.perf_counter() - started
        timings.append(dict(mode=name, seconds=elapsed, calls=len(samples) * 3, ms_per_call=elapsed / (len(samples) * 3) * 1000))
    providers = {}
    for name, engine in [('native', native), ('gather', gather)]:
        events = json.loads(Path(engine.end_profiling()).read_text())
        providers[name] = sorted({(event['args'].get('provider', ''), event['args'].get('op_name', '')) for event in events if event.get('cat') == 'Node'})
    assert all(provider == 'CUDAExecutionProvider' for provider, operation in providers['gather'])
    del native, gather, engine
    baseline = session(original)
    modified = session(root / 'audio-cubic-gather.onnx', True)
    files = sorted(options.source.glob('*.wav'))[:options.files]
    assert len(files) == options.files
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    count = 0
    for path in files:
        waveform, rate = load_audio_mono(path)
        for start, end, window in iter_model_windows(waveform, rate):
            feed = {'waveform': window[None, :]}
            expected = baseline.run(['audio_embedding'], feed)[0]
            actual = modified.run(['audio_embedding'], feed)[0]
            np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))
            count += 1
    events = json.loads(Path(modified.end_profiling()).read_text())
    cpu_nodes = Counter(event['args'].get('op_name') for event in events if event.get('cat') == 'Node' and event['args'].get('provider') == 'CPUExecutionProvider')
    assert 'Resize' not in cpu_nodes
    if preparation.get('pad_replaced'):
        assert not cpu_nodes
    assert signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == preparation['original_sha256']
    report = dict(scope='Operator microbenchmark with profiling and complete-window full-vector parity; not ingestion throughput or product acceptance', operator_samples=len(samples), operator_bit_exact=True, operator_timings=timings, operator_providers=providers, full_model_files=len(files), full_model_windows=count, raw_vectors_bit_exact=True, remaining_cpu_node_events=dict(cpu_nodes), source_signatures_unchanged=True, original_model_unchanged=True)
    (root / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()

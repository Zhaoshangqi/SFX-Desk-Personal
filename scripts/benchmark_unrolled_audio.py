import argparse
from concurrent.futures import ThreadPoolExecutor
import gc
import json
from pathlib import Path
import time
import threading

import numpy as np

from scripts.audio_batch_pilot import ORIGINAL, FAST_ROOT, SOURCE, digest, ensure_idle, compare_vectors
from scripts.unrolled_audio_graph import unroll_model, WindowGraphOwner, CudaWindowEngine


def prepare(root):
    import onnx
    root.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((FAST_ROOT / 'manifest.json').read_text(encoding='utf-8'))
    if digest(ORIGINAL) != manifest['source_sha256'] or digest(FAST_ROOT / 'audio.onnx') != manifest['artifact_sha256']:
        raise ValueError('Accepted source hash mismatch')
    model = onnx.load(FAST_ROOT / 'audio.onnx')
    records = []
    for branches in (2, 4):
        graph = unroll_model(model, branches)
        path = root / f'audio-unrolled{branches}.onnx'
        onnx.save(graph, path)
        records.append({'branches': branches, 'sha256': digest(path)})
    manifest['graphs'] = records
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({'prepared': str(root), 'graphs': records}), flush=True)


def verify(root, source, files, shards=1, captured_only=False):
    import onnxruntime as ort
    from sfx_model_kit.audio import load_audio_mono, iter_model_windows
    from sfx_model_kit.gpu_components import prepare_audio_gpu
    ensure_idle()
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    if ort.__version__ != manifest['runtime'] or digest(FAST_ROOT / 'audio.onnx') != manifest['artifact_sha256'] or digest(ORIGINAL) != manifest['source_sha256']:
        raise ValueError('Runtime or accepted model changed')
    for record in manifest['graphs']:
        if digest(root / f"audio-unrolled{record['branches']}.onnx") != record['sha256']:
            raise ValueError('Candidate hash changed')
    prepare_audio_gpu(['CUDAExecutionProvider'])
    paths = sorted(source.glob('*.wav'))[:files]
    if len(paths) != files or files < 1:
        raise ValueError('Not enough source files')
    signatures = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    generator = np.random.default_rng(20261009)
    windows = [np.zeros(480000, np.float32), generator.uniform(-.2, .2, 480000).astype(np.float32), np.full(480000, -0., np.float32)]
    for path in paths:
        waveform, rate = load_audio_mono(path)
        windows.extend(window for start, end, window in iter_model_windows(waveform, rate))
    values = np.ascontiguousarray(windows)
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 2
    settings.log_severity_level = 3
    def session(path):
        return ort.InferenceSession(str(path), sess_options=settings, providers=[('CUDAExecutionProvider', {'use_tf32': '0'}), 'CPUExecutionProvider'])
    original = session(ORIGINAL)
    reference = np.concatenate([original.run(None, {'waveform': window[None]})[0] for window in values])
    original = None
    gc.collect()
    accepted = session(FAST_ROOT / 'audio.onnx')
    baseline = np.concatenate([accepted.run(None, {'waveform': window[None]})[0] for window in values])
    report_path = root / f'verification-files{files}-owners{shards}.json'
    report = {'scope': 'Warm model calls only; not complete ingestion', 'files': files, 'windows': len(values), 'owners': shards, 'accepted_vs_original': compare_vectors(reference, baseline), 'candidates': []}
    if not report['accepted_vs_original']['raw_bit_exact']:
        raise RuntimeError('Accepted baseline failed exact parity')
    def infer_parallel(selected):
        with ThreadPoolExecutor(max_workers=16) as executor:
            return np.concatenate(list(executor.map(lambda window: accepted.run(None, {'waveform': window[None]})[0], selected)))
    for branches in (2, 4):
        for captured in ((True,) if captured_only else (False, True)):
            ensure_idle()
            started = time.perf_counter()
            owners = []
            try:
                for owner_index in range(shards):
                    owners.append(WindowGraphOwner(lambda: CudaWindowEngine(root / f'audio-unrolled{branches}.onnx', branches, captured)))
            except BaseException:
                for created in owners:
                    created.close()
                raise
            owner = owners[0]
            for created in owners:
                created.run(values[:branches])
            def infer(selected):
                outputs = []
                complete = len(selected) // branches * branches
                with ThreadPoolExecutor(max_workers=shards) as executor:
                    for position in range(0, complete, branches * shards):
                        batches = [selected[offset:offset + branches] for offset in range(position, min(complete, position + branches * shards), branches)]
                        futures = [executor.submit(owners[owner_index].run, batch) for owner_index, batch in enumerate(batches)]
                        outputs.extend(future.result() for future in futures)
                outputs.extend(accepted.run(None, {'waveform': window[None]})[0] for window in selected[complete:])
                return np.concatenate(outputs)
            try:
                actual = infer(values)
                entry = {'branches': branches, 'captured': captured, 'load_and_first_run_seconds': time.perf_counter() - started, 'normal': compare_vectors(reference, actual), 'reversed': compare_vectors(reference, infer(np.ascontiguousarray(values[::-1]))[::-1].copy()), 'timings': []}
                started_work = threading.Event()
                original_infer = owner.engine.infer
                def signalled_infer(batch):
                    started_work.set()
                    return original_infer(batch)
                owner.engine.infer = signalled_infer
                def cancel_running():
                    if started_work.is_set():
                        raise RuntimeError('Pilot cancellation')
                owner.checkpoint = cancel_running
                try:
                    owner.run(values[:branches])
                except RuntimeError as error:
                    if str(error) != 'Pilot cancellation':
                        raise
                else:
                    raise RuntimeError('Cancellation gate did not execute')
                owner.checkpoint = lambda: None
                owner.engine.infer = original_infer
                entry['cancel_and_reentry'] = compare_vectors(reference[:branches], owner.run(values[:branches]))
                for mode in ('baseline', 'candidate', 'candidate', 'baseline'):
                    started = time.perf_counter()
                    for repeat in range(3):
                        timed = infer_parallel(values) if mode == 'baseline' else infer(values)
                    entry['timings'].append({'mode': mode, 'seconds': time.perf_counter() - started})
                    if mode == 'baseline':
                        np.testing.assert_array_equal(reference.view('u4'), timed.view('u4'))
                    else:
                        np.testing.assert_array_equal(actual.view('u4'), timed.view('u4'))
                baseline_mean = np.mean([item['seconds'] for item in entry['timings'] if item['mode'] == 'baseline'])
                candidate_mean = np.mean([item['seconds'] for item in entry['timings'] if item['mode'] == 'candidate'])
                entry['model_only_elapsed_reduction_percent'] = float((1 - candidate_mean / baseline_mean) * 100)
                report['candidates'].append(entry)
                report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
                print(json.dumps(entry), flush=True)
            finally:
                for created in owners:
                    created.close()
                gc.collect()
    if signatures != [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]:
        raise RuntimeError('Source file signatures changed')
    report['sources_unchanged'] = True
    accepted = None
    gc.collect()
    report['all_owners_closed'] = True
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('All owners closed; process exit remains an external acceptance gate', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prepare', 'verify'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--files', type=int, default=10)
    parser.add_argument('--shards', type=int, choices=[1, 2, 4], default=1)
    parser.add_argument('--captured-only', action='store_true')
    arguments = parser.parse_args()
    if arguments.mode == 'prepare':
        prepare(arguments.root)
    else:
        verify(arguments.root, arguments.source, arguments.files, arguments.shards, arguments.captured_only)

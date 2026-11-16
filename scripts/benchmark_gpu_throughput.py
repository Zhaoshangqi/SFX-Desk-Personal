import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

import numpy as np

from sfx_model_kit.audio import iter_model_windows, load_audio_mono
from sfx_model_kit.runtime import ClapRuntime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--threads', type=int, default=2)
    parser.add_argument('--rounds', type=int, default=12)
    parser.add_argument('--workers', type=int, default=1)
    args = parser.parse_args()
    output = Path('.cache') / ('gpu-throughput-' + str(time.time_ns()))
    output.mkdir(parents=True)
    sample = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    windows = []
    started = time.perf_counter()
    for item in sample['files']:
        waveform, rate = load_audio_mono(Path(item['path']))
        windows.extend(np.ascontiguousarray(window[None, :]) for _, _, window in iter_model_windows(waveform, rate))
    report = {'scope': 'Real decoded audio windows repeated in RAM; GPU inference only, not full import', 'decode_seconds': time.perf_counter() - started, 'window_count': len(windows), 'threads': args.threads, 'rounds': args.rounds}
    runtime = ClapRuntime('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models', intra_op_threads=args.threads)
    started = time.perf_counter()
    session = runtime.audio_session
    assert 'CUDAExecutionProvider' in session.get_providers()
    report['load_seconds'] = time.perf_counter() - started
    expected = [session.run(['audio_embedding'], {'waveform': window})[0] for window in windows]
    report['workers'] = args.workers
    executor = ThreadPoolExecutor(max_workers=args.workers)
    def infer(window):
        return session.run(['audio_embedding'], {'waveform': window})[0]
    rates = []
    maximum_difference = 0.0
    for iteration in range(args.rounds):
        started = time.perf_counter()
        results = list(executor.map(infer, windows)) if args.workers > 1 else [infer(window) for window in windows]
        elapsed = time.perf_counter() - started
        rates.append(elapsed)
        maximum_difference = max(maximum_difference, max(float(np.max(np.abs(first - second))) for first, second in zip(expected, results)))
        print(json.dumps({'round': iteration, 'seconds': elapsed, 'windows_per_second': len(windows) / elapsed}), flush=True)
    report.update(seconds=rates, windows_per_second=len(windows) * args.rounds / sum(rates), max_absolute_difference=maximum_difference)
    executor.shutdown()
    np.save(output / 'vectors.npy', np.concatenate(expected))
    del session
    runtime._audio_session = None
    runtime.session_options.enable_profiling = True
    runtime.session_options.profile_file_prefix = str(output / 'ort')
    for window in windows:
        runtime.audio_session.run(['audio_embedding'], {'waveform': window})
    profile_path = runtime.audio_session.end_profiling()
    events = json.loads(Path(profile_path).read_text())
    providers = Counter()
    operations = Counter()
    for event in events:
        metadata = event.get('args', {})
        if event.get('cat') == 'Node' and metadata.get('provider'):
            providers[metadata['provider']] += event.get('dur', 0)
            operations[(metadata['provider'], metadata.get('op_name'), event['name'])] += event.get('dur', 0)
    report['profile_provider_microseconds'] = dict(providers)
    report['profile_hot_nodes'] = [{'node': key, 'microseconds': value} for key, value in operations.most_common(15)]
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('REPORT=' + str(output.resolve()), flush=True)
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()

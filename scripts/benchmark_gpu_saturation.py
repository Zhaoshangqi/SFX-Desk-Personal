import json
from pathlib import Path
import sqlite3
import subprocess
import time

import numpy as np

from sfx_model_kit.audio import iter_model_windows, load_audio_mono
from sfx_model_kit.runtime import ClapRuntime


def gpu_state():
    return subprocess.check_output([
        'nvidia-smi', '--query-gpu=name,memory.total,memory.used,utilization.gpu',
        '--format=csv,noheader',
    ], text=True).strip()


def ensure_idle():
    with sqlite3.connect('file:F:/SFX-Desk-Personal/data/app.sqlite3?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone(), 'Production scan active'


def main():
    ensure_idle()
    output = Path('.cache') / ('gpu-saturation-' + str(time.time_ns()))
    output.mkdir(parents=True)
    sample = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    windows, signatures = [], []
    for item in sample['files']:
        path = Path(item['path'])
        stat = path.stat()
        signatures.append((path, stat.st_size, stat.st_mtime_ns))
        waveform, rate = load_audio_mono(path)
        windows.extend(iter_model_windows(waveform, rate))
    runtime = ClapRuntime('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models', intra_op_threads=2)
    session = runtime.audio_session
    assert 'CUDAExecutionProvider' in session.get_providers()
    report = {'scope': 'Real windows decoded once in RAM; GPU-only, not complete ingestion',
              'windows': len(windows), 'gpu_before': gpu_state(),
              'inputs': [{'name': item.name, 'shape': item.shape, 'type': item.type} for item in session.get_inputs()], 'runs': []}
    print(json.dumps(report), flush=True)
    expected, spans = runtime._embed_parallel_windows(iter(windows), 4)
    shape = session.get_inputs()[0].shape
    if isinstance(shape[0], int) and shape[0] == 1:
        report['batch_support'] = 'Fixed batch=1; unmodified model cannot accept multi-window batches'
    else:
        try:
            batch = np.stack([window[2] for window in windows[:2]])
            result = session.run(['audio_embedding'], {'waveform': batch})[0]
            report['batch_probe_shape'] = list(result.shape)
        except Exception as error:
            report['batch_probe_error'] = str(error)
    for workers in (4, 8, 16, 16, 8, 4):
        ensure_idle()
        started = time.perf_counter()
        try:
            actual, actual_spans = runtime._embed_parallel_windows(iter(windows), workers)
            seconds = time.perf_counter() - started
            np.testing.assert_array_equal(actual, expected)
            assert spans == actual_spans
            result = {'workers': workers, 'seconds': seconds, 'windows_per_second': len(windows) / seconds,
                      'exact_parity': True, 'gpu_after': gpu_state()}
        except Exception as error:
            result = {'workers': workers, 'error': str(error)}
        report['runs'].append(result)
        (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(result), flush=True)
        if 'error' in result:
            break
    assert all((path.stat().st_size, path.stat().st_mtime_ns) == (size, modified) for path, size, modified in signatures)
    report['source_signatures_unchanged'] = True
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('REPORT=' + str(output.resolve()), flush=True)


if __name__ == '__main__':
    main()

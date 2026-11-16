import argparse
import json
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import threading
import time
import uuid

import numpy as np

from benchmark_window_ingestion import snapshot
from sfx_model_kit.desktop_indexer import EXTENSIONS


PROJECT = Path(__file__).resolve().parents[1]


def parse_pipeline_batches(value):
    batches = [int(item) for item in value.split(',')]
    if len(batches) != 4 or any(batch not in (32, 64, 128, 256) for batch in batches) or batches[0] != batches[3] or batches[1] != batches[2]:
        raise ValueError('Pipeline batches require four bounded ABBA values: 32/64/128/256')
    return batches


def check_formal_idle():
    database = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
        active = connection.execute("SELECT id,state FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling')").fetchall()
    if active:
        raise RuntimeError(f'Formal scans are active: {active}')


def scan(package, source, output, expected_count, *, pipeline_batch=None, shared_model_root=None, timeout_seconds=600, record_progress=False):
    check_formal_idle()
    output.mkdir()
    data = output / 'data'
    data.mkdir()
    with sqlite3.connect(data / 'app.sqlite3') as connection:
        for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
            connection.executescript((package / 'resources/worker/_internal/sfx_model_kit' / name).read_text(encoding='utf-8'))
    environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='1', PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output), CUDA_CACHE_PATH=str(output / 'cuda-cache'))
    environment.pop('SFX_FAST_AUDIO_ARTIFACT_ROOT', None)
    environment.pop('SFX_SCAN_REUSE_STATE_READER', None)
    for name in ('SFX_SCAN_PIPELINE', 'SFX_SCAN_METADATA_WORKERS', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH', 'SFX_SCAN_PREFETCH_RESAMPLE', 'SFX_SCAN_PIPELINE_BATCH'):
        environment.pop(name, None)
    if pipeline_batch is not None:
        environment['SFX_SCAN_PIPELINE_BATCH'] = str(pipeline_batch)
    messages = queue.Queue()
    with (output / 'worker.log').open('w', encoding='utf-8') as log:
        models = shared_model_root or package / 'resources/models'
        process = subprocess.Popen([str(package / 'resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(models)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf-8', env=environment, creationflags=subprocess.CREATE_NO_WINDOW)

        def read():
            for line in process.stdout:
                messages.put(json.loads(line))

        threading.Thread(target=read, daemon=True).start()

        def request(method, params=None):
            identifier = uuid.uuid4().hex
            process.stdin.write(json.dumps({'version': 1, 'id': identifier, 'method': method, 'params': params or {}}) + '\n')
            process.stdin.flush()
            result = messages.get(timeout=180)
            assert result.get('id') == identifier and not result.get('error'), result
            return result['result']

        try:
            assert request('health')['files'] == 0
            started = time.perf_counter()
            job = request('start_scan', {'root': str(source)})
            deadline = time.monotonic() + timeout_seconds
            samples = []
            next_sample = 0
            next_notice = 0
            while time.monotonic() < deadline:
                status = next(item for item in request('jobs') if item['id'] == job['jobId'])
                elapsed_now = time.perf_counter() - started
                if record_progress and (elapsed_now >= next_sample or status['state'] in ('completed', 'failed', 'paused')):
                    sample = {'seconds': elapsed_now, 'state': status['state'], 'progress': status['progress']}
                    samples.append(sample)
                    with (output / 'progress.jsonl').open('a', encoding='utf-8') as progress_log:
                        progress_log.write(json.dumps(sample, ensure_ascii=False) + '\n')
                    next_sample = elapsed_now + 1
                if record_progress and elapsed_now >= next_notice:
                    print(json.dumps({'seconds': round(elapsed_now, 1), 'stage': status['progress']['stage'], 'discovered': status['progress']['discovered'], 'vectors': status['progress']['vectors'], 'ucs': status['progress']['ucs']}), flush=True)
                    next_notice = elapsed_now + 60
                if status['state'] in ('completed', 'failed', 'paused'):
                    if status['state'] != 'completed' or status['progress']['stage'] == 'completed':
                        break
                time.sleep(.5 if record_progress else .05)
            elapsed = time.perf_counter() - started
            assert status['state'] == 'completed', status
            assert status['progress']['vectors']['written'] == expected_count and status['progress']['vectors']['failed'] == 0, status
            assert status['progress']['ucs']['written'] == expected_count and status['progress']['ucs']['failed'] == 0, status
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
                raise AssertionError('Isolated QA worker did not exit on EOF')
        assert process.returncode == 0, process.returncode
    lines = (output / 'worker.log').read_text(encoding='utf-8')
    assert "CLAP audio actual providers: ['CUDAExecutionProvider'" in lines
    assert 'CLAP fast audio accepted;' in lines
    result = {'package': str(package), 'database': str(data / 'app.sqlite3'), 'seconds': elapsed, 'filesPerSecond': expected_count / elapsed, 'progress': status['progress'], 'exitCode': process.returncode}
    result['pipelineBatchOverride'] = pipeline_batch
    if record_progress:
        result['samples'] = samples
    profile_lines = [line for line in lines.splitlines() if line.startswith('SFX packaged scan profile: ')]
    result['profile'] = json.loads(profile_lines[0].split(': ', 1)[1]) if profile_lines else None
    return result, snapshot(data / 'app.sqlite3')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--pipeline-batches', help='Four bounded ABBA pipeline batch overrides, for example32,128,128,32')
    parser.add_argument('--order', choices=['ABBA', 'BAAB'], default='ABBA')
    parser.add_argument('--shared-model-root', type=Path, help='Read-only common original model root to avoid differing model storage')
    parser.add_argument('--source', type=Path, help='Explicit read-only source directory for a different real comparison')
    parser.add_argument('--expected-count', type=int, help='Require an exact source count before running')
    options = parser.parse_args()
    if options.shared_model_root is not None:
        options.shared_model_root = options.shared_model_root.resolve(strict=True)
        assert (options.shared_model_root / 'manifest.json').is_file()
    assert options.pipeline_batches is None or options.order == 'ABBA'
    pipeline_batches = parse_pipeline_batches(options.pipeline_batches) if options.pipeline_batches is not None else [None] * 4
    packages = [options.baseline.resolve(strict=True), options.candidate.resolve(strict=True)]
    assert all(package.is_relative_to(PROJECT / 'portable-candidates') for package in packages)
    if options.source is None:
        groups = json.loads((PROJECT / '.cache/epic-stock-groups-20261009.json').read_text())
        source = Path(next(name for name in groups if 'Household Source' in name))
    else:
        source = options.source.resolve(strict=True)
    files = sorted(path for path in source.rglob('*') if path.is_file() and path.suffix.lower() in EXTENSIONS)
    assert len(files) == (options.expected_count if options.expected_count is not None else 2662)
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    output = Path('F:/SFX-Scan-Isolated-QA') / ('network-package-qa-' + uuid.uuid4().hex[:10])
    output.mkdir()
    report = {'source': str(source), 'files': len(files), 'runs': [], 'passed': False, 'timingScope': 'start_scan RPC through completed saving/refresh; fresh worker initialized, model load included; no UI or disk-cache flush'}
    baseline_snapshot = None
    report['order'] = options.order
    report['sharedModelRoot'] = str(options.shared_model_root) if options.shared_model_root else None
    sequence = (0, 1, 1, 0) if options.order == 'ABBA' else (1, 0, 0, 1)
    for position, selected in enumerate(sequence):
        result, current = scan(packages[selected], source, output / f'run-{position}', len(files), pipeline_batch=pipeline_batches[position], shared_model_root=options.shared_model_root)
        if baseline_snapshot is None:
            baseline_snapshot = current
        assert current[0] == baseline_snapshot[0] and current[1] == baseline_snapshot[1]
        assert np.array_equal(current[2].view('u4'), baseline_snapshot[2].view('u4'))
        if selected:
            assert result['profile'] == {'SFX_SCAN_PIPELINE': '1', 'SFX_SCAN_METADATA_WORKERS': '16', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '4'}, result['profile']
        result.update(configuration='candidate' if selected else 'baseline', rawBitParity=True, metadataUcsParity=True)
        report['runs'].append(result)
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({key: value for key, value in result.items() if key != 'progress'}), flush=True)
    assert signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    means = {name: sum(run['seconds'] for run in report['runs'] if run['configuration'] == name) / 2 for name in ('baseline', 'candidate')}
    report.update(passed=True, sourceSignaturesUnchanged=True, meanSeconds=means, throughputImprovementPercent=(means['baseline'] / means['candidate'] - 1) * 100, elapsedReductionPercent=(1 - means['candidate'] / means['baseline']) * 100)
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str(output / 'report.json'), flush=True)


if __name__ == '__main__':
    main()

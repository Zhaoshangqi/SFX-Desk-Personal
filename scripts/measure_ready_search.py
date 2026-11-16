import argparse
import json
import os
from pathlib import Path
import time
import uuid

from verify_packaged_history import JsonlWorker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', default='history-first-page-20260928-v28')
    parser.add_argument('--query', action='append', required=True)
    parser.add_argument('--test-root', type=Path)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    package = (root / 'portable-candidates' / arguments.version / 'SFX Desk Personal').resolve()
    if not package.is_relative_to(root / 'portable-candidates'):
        raise ValueError('Package must remain inside candidates')
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    models = package / 'resources/models'
    if arguments.test_root:
        test_root = arguments.test_root.resolve()
        if test_root.parent != Path('F:/') or not test_root.name.startswith('SFX-Desk-Speed-Test-') or not (test_root / 'setup.json').is_file():
            raise ValueError('Only an existing isolated F: test copy is permitted')
        data, models = test_root / 'data', test_root / 'models'
    output = root / '.cache' / ('ready-search-' + uuid.uuid4().hex[:8])
    output.mkdir()
    environment = dict(os.environ, PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output),
                       SFX_DISABLE_SEARCH_WARMUP='0', SFX_NATIVE_MAPPED_MODELS='0', SFX_SEARCH_DETAIL_TIMING='1')
    report = dict(boundary='Owned fresh packaged worker, real isolated catalog, wait for actual warmup ready before querying. Startup separately reported. No OS-cache flush or native UI rendering.', samples=[])
    started = time.perf_counter()
    worker = JsonlWorker([str(package / 'resources/worker/sfx-worker.exe'), '--data', str(data),
                         '--models', str(models)], output, environment, 'ready')
    report['spawnMs'] = (time.perf_counter() - started) * 1000
    try:
        deadline = time.monotonic() + 90
        while True:
            health = worker.request('health', timeout=30)
            state = health['searchWarmup']['state']
            if state == 'ready':
                break
            if state in ('partial', 'cancelled', 'closed') or time.monotonic() >= deadline:
                raise RuntimeError('Warmup failed: ' + json.dumps(health['searchWarmup']))
            time.sleep(.1)
        report['launchToReadyMs'] = (time.perf_counter() - started) * 1000
        report['warmup'] = health['searchWarmup']
        for query in arguments.query:
            params = dict(query=query, mode='hybrid', retrieval_policy=dict(version=1, mode='focused'), limit=200)
            first_started = time.perf_counter()
            result = worker.request('search', params, timeout=60)
            first_ms = (time.perf_counter() - first_started) * 1000
            repeat_started = time.perf_counter()
            repeated = worker.request('search', params, timeout=60)
            repeat_ms = (time.perf_counter() - repeat_started) * 1000
            for response in (result, repeated):
                assert response['totalIsExact'] and not response['approximate']
            fields = ('id', 'score', 'keywordScore', 'semanticScore')
            assert result['total'] == repeated['total']
            assert [tuple(row.get(field) for field in fields) for row in result['results']] == [tuple(row.get(field) for field in fields) for row in repeated['results']]
            report['samples'].append(dict(query=query, responseMs=first_ms, repeatResponseMs=repeat_ms,
                                          result=result, repeated=repeated))
            print(query, round(first_ms, 3), round(repeat_ms, 3), flush=True)
        worker.eof()
    finally:
        worker.cleanup()
        report['process'] = worker.record
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

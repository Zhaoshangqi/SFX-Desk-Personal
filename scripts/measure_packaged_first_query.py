import json
import argparse
import os
from pathlib import Path
import time
import uuid

from verify_packaged_history import JsonlWorker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--query', default='枪械')
    parser.add_argument('--hot-query')
    parser.add_argument('--reverse', action='store_true')
    parser.add_argument('--old-version', default='prepared-cold-20260923-v25')
    parser.add_argument('--new-version', default='native-cold-20260928-v26')
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('packaged-first-' + uuid.uuid4().hex[:8])
    output.mkdir()
    report = dict(boundary='Actual packaged worker process launch to first response, real isolated catalog. No native window or render, no OS-cache flush. Model warmup disabled to measure immediate first search.', samples=[])
    versions = [arguments.old_version, arguments.new_version]
    for version in (versions[::-1] if arguments.reverse else versions):
        package = root / 'portable-candidates' / version / 'SFX Desk Personal'
        if not package.resolve().is_relative_to(root / 'portable-candidates'):
            raise ValueError('Package must remain inside candidate directory')
        environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP='1', PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output))
        started = time.perf_counter()
        worker = JsonlWorker([str(package / 'resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(package / 'resources/models')], output, environment, version)
        spawned = time.perf_counter()
        try:
            result = worker.request('search', dict(query=arguments.query, mode='hybrid', retrieval_policy=dict(version=1, mode='focused'), limit=200), timeout=120)
            elapsed = (time.perf_counter()-started)*1000
            assert result['totalIsExact'] and not result['approximate']
            repeated = worker.request('search', dict(query=arguments.query, mode='hybrid', retrieval_policy=dict(version=1, mode='focused'), limit=200), timeout=120)
            sample = dict(version=version, spawnMs=(spawned-started)*1000, launchToFirstResultMs=elapsed, result=result, repeated=repeated)
            if arguments.hot_query:
                hot_started = time.perf_counter()
                sample['hotResult'] = worker.request('search', dict(query=arguments.hot_query, mode='hybrid', retrieval_policy=dict(version=1, mode='focused'), limit=200), timeout=120)
                sample['hotResponseMs'] = (time.perf_counter() - hot_started) * 1000
            worker.eof()
            sample['exitCode'] = worker.record['exitCode']
            report['samples'].append(sample)
            (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
            print(version, elapsed, result['performance']['totalMs'], repeated['performance']['totalMs'], flush=True)
        finally:
            worker.cleanup()
    def signature(sample):
        result = sample['result']
        return result['total'], [(row['id'], row.get('score'), row.get('keywordScore'), row.get('semanticScore')) for row in result['results']]
    assert signature(report['samples'][0]) == signature(report['samples'][1])
    if arguments.hot_query:
        assert signature(dict(result=report['samples'][0]['hotResult'])) == signature(dict(result=report['samples'][1]['hotResult']))
    assert all(sample['exitCode'] == 0 for sample in report['samples'])
    report['exactPageParity'] = True
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

import time

PROCESS_STARTED = time.perf_counter()

import hashlib
import json
from pathlib import Path
import uuid

from benchmark_scalable_service import isolated_sqlite
from sfx_model_kit.desktop_service import DesktopService


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('first-exact-search-' + uuid.uuid4().hex[:8])
    output.mkdir()
    report = dict(boundary='Fresh source process with unloaded inference sessions and fresh query caches; existing catalog/index caches and OS file cache retained. No native UI or process spawn timing.')
    with isolated_sqlite(data):
        started = time.perf_counter()
        service = DesktopService(data, root / 'portable-candidates/startup-policy-20260923-v23/SFX Desk Personal/resources/models')
        report['constructMs'] = (time.perf_counter() - started) * 1000
        try:
            service.translation_restart.path = data / 'cache' / (output.name + '-translation.sqlite3')
            service.models()._text_restart._cache.path = data / 'cache' / (output.name + '-text.sqlite3')
            report['beforeFirstQueryMs'] = (time.perf_counter() - PROCESS_STARTED) * 1000
            for label in ('first', 'repeat'):
                started = time.perf_counter()
                result = service.search('森林里的鸟叫', retrieval_policy=dict(version=1, mode='focused'), limit=200)
                report[label] = dict(ms=(time.perf_counter() - started) * 1000,
                    performance=result['performance'], total=result['total'],
                    digest=hashlib.sha256(service.search_sessions.get(result['sessionId']).rows.tobytes()).hexdigest())
                assert result['totalIsExact'] and not result['approximate']
            assert report['first']['digest'] == report['repeat']['digest']
            report['annState'] = service.ann_preview.status()['state']
        finally:
            service.close()
    target = output / 'report.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(target, flush=True)


if __name__ == '__main__':
    main()

import hashlib
import json
import os
from pathlib import Path
import sys
import time
import uuid

for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
    os.environ.setdefault(variable, '4')

from benchmark_scalable_service import isolated_sqlite
from measure_fast_search import QUERIES
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.exact_math import available


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('exact-search-' + uuid.uuid4().hex[:8])
    output.mkdir()
    models = root / 'portable-candidates/exact-search-20260923-v20/SFX Desk Personal/resources/models'
    report = dict(boundary='Isolated source backend, full focused search, fresh query caches; OS caches not flushed; no UI timing.', samples=[])
    report['nativeExactMath'] = available()
    with isolated_sqlite(data):
        service = DesktopService(data, models)
        try:
            service.translation_restart.path = data / 'cache' / (output.name + '-translation.sqlite3')
            service.models()._text_restart._cache.path = data / 'cache' / (output.name + '-text.sqlite3')
            started = time.monotonic()
            service.start_search_warmup(delay_seconds=0)
            deadline = started + 240
            while service.search_warmup.status()['state'] != 'ready':
                if time.monotonic() > deadline:
                    raise RuntimeError(str(service.search_warmup.status()))
                time.sleep(.2)
            report['preparationSeconds'] = time.monotonic() - started
            for query in QUERIES:
                sample = dict(query=query)
                for label in ('fresh', 'repeat'):
                    started = time.perf_counter()
                    result = service.search(query, retrieval_policy=dict(version=1, mode='focused'), limit=100)
                    snapshot = service.search_sessions.get(result['sessionId'])
                    sample[label] = dict(ms=(time.perf_counter()-started)*1000, total=result['total'],
                        digest=hashlib.sha256(snapshot.rows.tobytes()).hexdigest(),
                        performance=result.get('performance'), retrieval=result.get('retrieval'))
                    assert not result['approximate'] and result['totalIsExact']
                assert sample['fresh']['digest'] == sample['repeat']['digest']
                report['samples'].append(sample)
                (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        finally:
            service.close()
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()

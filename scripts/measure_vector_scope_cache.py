import hashlib
import json
import os
from pathlib import Path
import time
import uuid

for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
    os.environ.setdefault(variable, '4')

from benchmark_scalable_service import isolated_sqlite
from measure_fast_search import QUERIES
from sfx_model_kit.desktop_service import DesktopService


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('vector-scope-pairs-' + uuid.uuid4().hex[:8])
    output.mkdir()
    report = dict(boundary='Same isolated service, alternating cache enabled/disabled, warmed query and model; complete search, no UI timing.', samples=[])
    with isolated_sqlite(data):
        service = DesktopService(data, root / 'portable-candidates/exact-translation-20260923-v21/SFX Desk Personal/resources/models')
        try:
            service.start_search_warmup(delay_seconds=0)
            deadline = time.monotonic() + 240
            while service.search_warmup.status()['state'] != 'ready':
                if time.monotonic() > deadline:
                    raise RuntimeError(str(service.search_warmup.status()))
                time.sleep(.2)
            for index, query in enumerate(QUERIES):
                sample = dict(query=query)
                order = ('enabled', 'disabled') if index % 2 else ('disabled', 'enabled')
                for label in order:
                    cache = service.vector_cache
                    cache.selections.clear()
                    cache.cached_selection_bytes = 0
                    cache.max_selection_bytes = 16 * 1024 * 1024 if label == 'enabled' else 0
                    options = dict(retrieval_policy=dict(version=1, mode='focused'), limit=100)
                    service.search(query, **options)
                    started = time.perf_counter()
                    result = service.search(query, **options)
                    sample[label] = dict(ms=(time.perf_counter()-started)*1000,
                        vectorsMs=result['performance']['stagesMs']['vectors'],
                        digest=hashlib.sha256(service.search_sessions.get(result['sessionId']).rows.tobytes()).hexdigest(),
                        selectionBytes=cache.cached_selection_bytes, selectionEntries=len(cache.selections))
                assert sample['enabled']['digest'] == sample['disabled']['digest']
                report['samples'].append(sample)
                (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        finally:
            service.close()
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

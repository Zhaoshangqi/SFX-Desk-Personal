import hashlib
import json
from pathlib import Path
import time
import uuid

from benchmark_scalable_service import isolated_sqlite
from measure_fast_search import QUERIES
from sfx_model_kit import desktop_service


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('columnar-search-pairs-' + uuid.uuid4().hex[:8])
    output.mkdir()
    report = dict(boundary='Isolated backend, alternating warmed complete searches; no UI timing.', samples=[])
    original = desktop_service.fuse_catalog_rankings
    with isolated_sqlite(data):
        service = desktop_service.DesktopService(data, root / 'portable-candidates/startup-policy-20260923-v23/SFX Desk Personal/resources/models')
        try:
            service.start_search_warmup(delay_seconds=0)
            deadline = time.monotonic() + 240
            while service.search_warmup.status()['state'] != 'ready':
                if time.monotonic() > deadline:
                    raise RuntimeError(str(service.search_warmup.status()))
                time.sleep(.2)
            for index, query in enumerate(QUERIES):
                sample = dict(query=query)
                for label in (('new', 'old') if index % 2 else ('old', 'new')):
                    def fuse(semantic, lexical, *, sort_results=True, columnar=False):
                        return original(semantic, lexical, sort_results=sort_results, columnar=columnar and label == 'new')

                    desktop_service.fuse_catalog_rankings = fuse
                    options = dict(retrieval_policy=dict(version=1, mode='focused'), limit=100)
                    service.search(query, **options)
                    started = time.perf_counter()
                    result = service.search(query, **options)
                    sample[label] = dict(ms=(time.perf_counter()-started)*1000,
                        fusionMs=result['performance']['stagesMs']['fusion'],
                        digest=hashlib.sha256(service.search_sessions.get(result['sessionId']).rows.tobytes()).hexdigest())
                    assert result['totalIsExact'] and not result['approximate']
                assert sample['new']['digest'] == sample['old']['digest']
                report['samples'].append(sample)
                (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        finally:
            desktop_service.fuse_catalog_rankings = original
            service.close()
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

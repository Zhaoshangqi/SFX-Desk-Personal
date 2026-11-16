import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
    os.environ.setdefault(variable, '4')

from benchmark_scalable_service import isolated_sqlite
from sfx_model_kit.desktop_service import DesktopService


def main():
    sys.stdout.reconfigure(encoding='utf8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--fresh-verification', action='store_true')
    parser.add_argument('--models', type=Path)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    models = arguments.models or root / 'portable-candidates/history-status-20260922-v16/SFX Desk Personal/resources/models'
    output = root / '.cache' / ('chinese-focused-' + uuid.uuid4().hex[:8])
    output.mkdir()
    samples = []
    with isolated_sqlite(data):
        service = DesktopService(data, models)
        if arguments.fresh_verification:
            for cache in (service.translation_restart, service.model_verification_restart, service.translation_verification_restart):
                cache.path = data / 'cache' / (output.name + '-' + cache.path.name)
        service.start_search_warmup(delay_seconds=0)
        try:
            for query in ('左轮', '弓箭', '蛛丝发射'):
                started = time.perf_counter()
                before = service.search_warmup.status()
                with service.search_priority.foreground():
                    response = service.search(query, mode='hybrid', retrieval_policy={'version': 1, 'mode': 'focused'}, limit=200)
                elapsed = (time.perf_counter() - started) * 1000
                snapshot = service.search_sessions.get(response['sessionId'])
                assert response['total'] <= 2000
                assert len(snapshot.rows) == response['total']
                assert service.history.flush(timeout=30)['drained']
                samples.append(dict(query=query, elapsedMs=elapsed, total=response['total'],
                                    performance=response.get('performance'), warmupBefore=before,
                                    firstNames=[row['fileName'] for row in response['results'][:5]]))
                print(json.dumps(samples[-1], ensure_ascii=False), flush=True)
        finally:
            service.close()
    report = output / 'report.json'
    report.write_text(json.dumps(dict(boundary='Actual Chinese translation and CLAP models; isolated 238k fixture; first process query immediately after warmup start. Existing text-embedding restart cache may hit; OS cache not flushed. No IPC/UI paint measurement or claim of original ranking parity.', threadEnvironment={name: os.environ.get(name) for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS')}, freshVerification=arguments.fresh_verification, samples=samples), ensure_ascii=False, indent=2), encoding='utf8')
    print(report, flush=True)


if __name__ == '__main__':
    main()

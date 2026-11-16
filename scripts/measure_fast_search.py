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


QUERIES = ['左轮', '弓箭', '蛛丝发射', '剑鸣', '脚步', '金属碰撞', '玻璃破碎', '火焰', '宇宙飞船', '枪械换弹',
           '森林里的鸟叫', '雨滴打在金属屋顶上', '木门缓慢打开', '水下气泡', '布料摩擦', '魔法冲击',
           '汽车发动机启动', '重型机器人移动', '雷声', '人群欢呼']


def main():
    sys.stdout.reconfigure(encoding='utf8')
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    output = root / '.cache' / ('fast-search-' + uuid.uuid4().hex[:8])
    output.mkdir()
    models = root / 'portable-candidates/search-cache-20260923-v18/SFX Desk Personal/resources/models'
    report = dict(boundary='Isolated real catalog, source service, ready-state backend timings, fresh query caches. OS cache not flushed. No native UI timing or automatic quality certification.', samples=[])
    started = time.monotonic()
    with isolated_sqlite(data):
        service = DesktopService(data, models)
        try:
            service.translation_restart.path = data / 'cache' / (output.name + '-translations.sqlite3')
            runtime = service.models()
            runtime._text_restart._cache.path = data / 'cache' / (output.name + '-text.sqlite3')
            service.start_search_warmup(delay_seconds=0)
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                state = service.ann_preview.status()
                if state['state'] == 'unavailable':
                    raise RuntimeError(str(state))
                if state['state'] == 'ready' and service.search_warmup.status()['state'] == 'ready':
                    break
                time.sleep(.2)
            else:
                raise RuntimeError(str((service.ann_preview.status(), service.search_warmup.status())))
            report['preparationSeconds'] = time.monotonic() - started
            report['ann'] = service.ann_preview.status()
            for query in QUERIES:
                before = time.perf_counter()
                fast = service.search(query, retrieval_policy=dict(version=1, mode='fast'), limit=100)
                fast_ms = (time.perf_counter() - before) * 1000
                before = time.perf_counter()
                full = service.search(query, retrieval_policy=dict(version=1, mode='focused'), limit=100)
                full_ms = (time.perf_counter() - before) * 1000
                overlap = {}
                for depth in (20, 100):
                    expected = {row['id'] for row in full['results'][:depth]}
                    observed = {row['id'] for row in fast['results'][:depth]}
                    overlap[str(depth)] = len(expected & observed) / len(expected) if expected else None
                sample = dict(query=query, fastMs=fast_ms, fullCachedMs=full_ms, fastTotal=fast['total'], fullTotal=full['total'],
                              execution=fast.get('searchExecution'), overlap=overlap, performance=fast.get('performance'))
                report['samples'].append(sample)
                print(json.dumps(sample, ensure_ascii=False), flush=True)
                (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        finally:
            report['finalAnn'] = service.ann_preview.status()
            service.close()
            (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

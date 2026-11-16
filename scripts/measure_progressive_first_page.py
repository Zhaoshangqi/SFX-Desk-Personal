import hashlib
import json
from pathlib import Path
import sys
import time
import uuid

import numpy as np

from benchmark_scalable_service import isolated_sqlite, source_hashes
from sfx_model_kit.ann_preview import AnnPreview
from sfx_model_kit.desktop_service import DesktopService


def main():
    root = Path(__file__).resolve().parents[1]
    group = root / '.cache/scalable-service-current-repeat-20260922/current'
    data = group / 'optimized/data'
    output = root / '.cache' / ('progressive-first-page-' + uuid.uuid4().hex[:8])
    output.mkdir()
    hashes = source_hashes()
    samples = []
    with isolated_sqlite(data):
        service = DesktopService(data, data / 'models-not-used')
        service.ann_preview.close()
        service.ann_preview = AnnPreview(service.database, root / '.cache/ann-preview-238k-20260922', service.search_priority)
        service.ann_preview.start()
        deadline = time.monotonic() + 90
        while service.ann_preview.status()['state'] != 'ready':
            state = service.ann_preview.status()
            if state['state'] == 'unavailable' or time.monotonic() > deadline:
                raise AssertionError(state)
            time.sleep(.05)
        try:
            for iteration in range(2):
                for query in range(2):
                    config = json.loads((group / f'query-{query}-cold-0-optimized.config.json').read_text(encoding='utf8'))
                    embedding = np.asarray(config['embedding'], dtype=np.float32)
                    class Runtime:
                        def embed_text(self, text):
                            assert text == config['query']
                            return embedding.copy()
                    service.runtime = Runtime()
                    events = []
                    original = service.search_progress_store.publish
                    started = time.perf_counter()
                    def publish(*args, **kwargs):
                        result = original(*args, **kwargs)
                        if result:
                            events.append(dict(stage=kwargs['stage'], approximate=kwargs['approximate'], readyMs=(time.perf_counter() - started) * 1000))
                        return result
                    service.search_progress_store.publish = publish
                    try:
                        response = service.search(query=config['query'], mode='hybrid', limit=200, progress_id=f'measure-{iteration}-{query}')
                    finally:
                        service.search_progress_store.publish = original
                    total_ms = (time.perf_counter() - started) * 1000
                    rows = service.search_sessions.get(response['sessionId']).rows.tobytes()
                    assert rows == Path(config['expected']).read_bytes()
                    assert [event['stage'] for event in events] == ['candidates', 'finalizing'], events
                    assert service.history.flush(timeout=30)['drained']
                    samples.append(dict(query=config['query'], iteration=iteration, events=events, completeMs=total_ms, fullParity=True, snapshotSha256=hashlib.sha256(rows).hexdigest(), performance=response['performance']))
                    print(json.dumps(samples[-1]), flush=True)
        finally:
            service.close()
    assert hashes == source_hashes()
    report = output / 'report.json'
    report.write_text(json.dumps(dict(boundary='Isolated actual service pipeline, retained restart caches and existing ANN artifacts, saved English embeddings. No model/translation/IPC/UI timing; progress publish time is not paint time; 250ms polling can add delay. Full exact oracle byte parity.', sourceHashes=hashes, samples=samples), indent=2), encoding='utf8')
    print(report, flush=True)


if __name__ == '__main__':
    main()

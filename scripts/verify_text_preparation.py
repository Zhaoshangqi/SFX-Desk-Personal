import json
from pathlib import Path
import time
import uuid

import numpy as np

from sfx_model_kit.runtime import ClapRuntime


def main():
    root = Path(__file__).resolve().parents[1]
    directory = root / '.cache' / ('text-preparation-' + uuid.uuid4().hex[:10])
    directory.mkdir()
    cache = directory / 'text.sqlite3'
    models = root / 'models'
    def runtime():
        return ClapRuntime(models, providers=['CPUExecutionProvider'], intra_op_threads=4, text_cache_path=cache)
    first = runtime()
    expected = first.embed_text('sound effect')
    del first
    second = runtime()
    started = time.perf_counter()
    actual = second.embed_text('sound effect')
    hit_ms = (time.perf_counter() - started) * 1000
    assert np.array_equal(actual, expected)
    assert second._text_session is None and second._tokenizer is None
    started = time.perf_counter()
    second.prepare_text()
    preparation_ms = (time.perf_counter() - started) * 1000
    assert second._text_session is not None and second._tokenizer is not None
    started = time.perf_counter()
    novel = second.embed_text('a metallic bow string vibrating after an arrow release')
    novel_ms = (time.perf_counter() - started) * 1000
    assert novel.shape == (1, 512) and np.isfinite(novel).all()
    assert np.allclose(np.linalg.norm(novel, axis=1), 1, atol=1e-5)
    report = directory / 'report.json'
    report.write_text(json.dumps(dict(passed=True, cachedQueryMs=hit_ms, explicitPreparationMs=preparation_ms,
        uncachedQueryAfterPreparationMs=novel_ms, providers=second.text_session.get_providers(),
        boundary='Real CPU text model; isolated fresh persistent cache, second runtime in same process, not cold OS or service/UI benchmark. Shows cached warm query alone leaves native resources lazy; explicit preparation initializes them.'), indent=2), encoding='utf8')
    print(report, flush=True)


if __name__ == '__main__':
    main()

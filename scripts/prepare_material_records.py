import json
from pathlib import Path
import time

from sfx_model_kit.material_record_cache import MaterialRecordCache
from sfx_model_kit.search_tree import catalog_read


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
    cache = MaterialRecordCache(data / 'app.sqlite3', restart_path=data / 'cache/material-records-v1.sqlite3')
    started = time.perf_counter()
    try:
        with catalog_read(data / 'app.sqlite3') as connection:
            prepared = cache.prepare(connection)
        report = dict(prepared=prepared, elapsedMs=(time.perf_counter() - started) * 1000,
                      retainedRows=cache.retained_rows, retainedBytes=cache.retained_bytes,
                      boundary='One-time preparation on isolated catalog only; not a query or startup measurement.')
        (root / '.cache/material-record-preparation.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print(json.dumps(report), flush=True)
        assert prepared
    finally:
        cache.close()


if __name__ == '__main__':
    main()

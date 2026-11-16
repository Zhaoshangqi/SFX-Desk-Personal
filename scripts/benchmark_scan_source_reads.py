from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import time


def ensure_idle():
    with sqlite3.connect('file:F:/SFX-Desk-Personal/data/app.sqlite3?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone(), 'Production scan active'


def consume(path):
    buffer = bytearray(4 * 1024 * 1024)
    total = 0
    with path.open('rb', buffering=0) as stream:
        while True:
            size = stream.readinto(buffer)
            if not size:
                return total
            total += size


def main():
    ensure_idle()
    reference = json.loads(Path('F:/SFX-Scan-Isolated-QA/window-ingestion-1790734091676852900/report.json').read_text(encoding='utf-8'))
    files = sorted(Path(reference['source']).glob('*.wav'))
    assert len(files) == reference['files']
    signatures = [(path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    expected = sum(size for size, modified in signatures)
    report = {'scope': 'Read all source bytes only; no decode, resampling, GPU, metadata extraction or index writes. OS cache not flushed; not a physical disk bandwidth measurement.',
              'source': reference['source'], 'files': len(files), 'bytes': expected, 'runs': []}
    output = Path('.cache') / ('source-reads-' + str(time.time_ns()) + '.json')
    for workers in (1, 4, 4, 1):
        ensure_idle()
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as executor:
            actual = sum(executor.map(consume, files))
        seconds = time.perf_counter() - started
        assert actual == expected
        result = {'workers': workers, 'seconds': seconds, 'MiB_per_second': expected / 1024**2 / seconds}
        report['runs'].append(result)
        print(json.dumps(result), flush=True)
    assert signatures == [(path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report['source_signatures_unchanged'] = True
    output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('REPORT=' + str(output.resolve()), flush=True)


if __name__ == '__main__':
    main()

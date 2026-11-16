import json
from pathlib import Path
import sqlite3
import time
import uuid

from sfx_model_kit.desktop_store import initialize
from sfx_model_kit.search_history import SearchHistory


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / '.cache' / ('history-checkpoint-' + uuid.uuid4().hex[:8])
    output.mkdir()
    database = output / 'app.sqlite3'
    with sqlite3.connect(database) as connection:
        connection.executescript((root / 'src/sfx_model_kit/desktop_initial_schema.sql').read_text(encoding='utf8'))
    initialize(database)
    history = SearchHistory(database, output / 'history.sqlite3')
    history._start_projector = lambda: None
    samples = []
    try:
        for position in range(8):
            for mode in (('ordinary', 'retained-reader') if position % 2 == 0 else ('retained-reader', 'ordinary')):
                guard = None
                if mode == 'retained-reader':
                    guard = sqlite3.connect(history.journal_path.as_uri() + '?mode=ro', uri=True)
                    guard.execute('PRAGMA user_version').fetchone()
                try:
                    started = time.perf_counter()
                    accepted = history.enqueue(dict(query='door', mode='keyword'))
                    elapsed = (time.perf_counter() - started) * 1000
                    assert accepted['durable']
                    samples.append(dict(mode=mode, elapsedMs=elapsed, receipt=accepted['receiptId']))
                finally:
                    if guard is not None:
                        guard.close()
    finally:
        history.close(timeout=0)
    reopened = SearchHistory(database, history.journal_path)
    try:
        assert all(reopened.receipt(sample['receipt'])['durable'] for sample in samples)
        report = dict(boundary='Synthetic isolated journal; FULL synchronous admission with projection disabled. Alternating order, reader close excluded from enqueue time. Normal close/reopen, not power-loss testing.', samples=samples)
        (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print(json.dumps(report), flush=True)
        print(output / 'report.json', flush=True)
    finally:
        reopened.close(timeout=3)


if __name__ == '__main__':
    main()

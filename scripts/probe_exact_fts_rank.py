import json
from pathlib import Path
import sqlite3
import time
import uuid

from sfx_model_kit.native_rank import BM25_WEIGHTS, LEXICAL_LIMIT


def main():
    root = Path(__file__).resolve().parents[1]
    database = root / '.cache/scalable-service-current-repeat-20260922/current/optimized/data/semantic-text-v1.sqlite3'
    output = root / '.cache' / ('exact-fts-rank-' + uuid.uuid4().hex[:8] + '.json')
    weights = ','.join(str(value) for value in BM25_WEIGHTS)
    samples = []
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
        tables = connection.execute('SELECT table_name FROM libraries ORDER BY library_id').fetchall()
        for position, expression in enumerate(('"wind"', '"rain"', '"metal" OR "impact"', '"bow" OR "arrow"', '"gun"', '"water"', '"footsteps"', '"cloth"')):
            results, timings, ties = {}, {}, 0
            for mode in (('old', 'rank') if position % 2 == 0 else ('rank', 'old')):
                started = time.perf_counter()
                rows = []
                for (table,) in tables:
                    quoted = '"' + table.replace('"', '""') + '"'
                    if mode == 'old':
                        rows.extend(connection.execute(f'SELECT rowid,bm25({quoted},{weights}) AS score FROM {quoted} WHERE {quoted} MATCH ? ORDER BY score LIMIT ?', (expression, LEXICAL_LIMIT)))
                    else:
                        found = connection.execute(f'SELECT rowid,rank FROM {quoted} WHERE {quoted} MATCH ? AND rank MATCH ? ORDER BY rank LIMIT ?', (expression, 'bm25(' + weights + ')', LEXICAL_LIMIT + 1)).fetchall()
                        if len(found) > LEXICAL_LIMIT and found[-1][1] == found[-2][1]:
                            ties += 1
                            found = connection.execute(f'SELECT rowid,bm25({quoted},{weights}) AS score FROM {quoted} WHERE {quoted} MATCH ? ORDER BY score LIMIT ?', (expression, LEXICAL_LIMIT)).fetchall()
                        rows.extend(sorted(found, key=lambda row: (row[1], row[0]))[:LEXICAL_LIMIT])
                results[mode] = rows
                timings[mode] = (time.perf_counter() - started) * 1000
            sample = dict(query=expression, milliseconds=timings, identical=results['old'] == results['rank'], cutoffTieFallbacks=ties, count=len(results['old']))
            samples.append(sample)
            print(json.dumps(sample), flush=True)
            output.write_text(json.dumps(samples, indent=2), encoding='utf8')
    print(output, flush=True)


if __name__ == '__main__':
    main()

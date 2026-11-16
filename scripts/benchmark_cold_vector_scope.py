import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import statistics
import time

import numpy as np

from benchmark_exact_hotpath import LegacyVectorCache
from sfx_model_kit.vector_search import VectorSearchCache


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = args.report.resolve()
    if not output.is_relative_to(root / '.cache') or output.exists():
        raise ValueError('Use a fresh cache report')
    database = root / '.cache/exact-hotpath-20260922/service-trial2/data/app.sqlite3'
    report = {'boundary': 'empty mapping cache; read-only scope probe only, OS caches uncontrolled; no model, vector product, snapshot or UI', 'scopes': {}}
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('BEGIN')
        generations = connection.execute("SELECT g.*,COALESCE(r.revision,0) AS mapping_revision FROM vector_generations g LEFT JOIN vector_mapping_revisions r ON r.generation_id=g.id WHERE g.state='active'").fetchall()
        all_ids = np.asarray([row[0] for row in connection.execute('SELECT id FROM audio_files WHERE available=1 ORDER BY id')], dtype=np.int64)
        active_ids = {generation['id'] for generation in generations}
        scopes = {'all': all_ids, 'small': all_ids[:100], 'middle-quarter': all_ids[len(all_ids)//2:len(all_ids)*3//4]}
        for name, allowed in scopes.items():
            timings = {'baseline': [], 'optimized': []}
            statements = {'baseline': [], 'optimized': []}
            expected = LegacyVectorCache()._relevant_generations(connection, generations, allowed) & active_ids
            for repeat in range(5):
                variants = [('baseline', LegacyVectorCache), ('optimized', VectorSearchCache)]
                for label, factory in variants if repeat % 2 == 0 else reversed(variants):
                    observed = []
                    connection.set_trace_callback(observed.append)
                    started = time.perf_counter()
                    actual = factory()._relevant_generations(connection, generations, allowed)
                    elapsed = (time.perf_counter() - started) * 1000
                    connection.set_trace_callback(None)
                    assert actual & active_ids == expected
                    timings[label].append(elapsed)
                    statements[label].append(len(observed))
            report['scopes'][name] = {'allowed': len(allowed), 'generations': len(generations), 'parity': True,
                                     'samplesMs': timings, 'sqlStatements': statements,
                                     'medianMs': {label: statistics.median(values) for label, values in timings.items()}}
            print(name, report['scopes'][name]['medianMs'], statements, flush=True)
    output.write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()

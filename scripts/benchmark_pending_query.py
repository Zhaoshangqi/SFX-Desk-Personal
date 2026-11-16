from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import statistics
import time
from types import SimpleNamespace
from unittest.mock import patch

from sfx_model_kit import desktop_indexer


class CapturedQuery(Exception):
    pass


def pending_query(database, library_id, names):
    captured = {}

    class Capture:
        def execute(self, statement, parameters):
            captured.update(statement=statement, parameters=parameters)
            raise CapturedQuery()

    @contextmanager
    def capture(database):
        yield Capture()

    manager = object.__new__(desktop_indexer.IndexManager)
    manager.service = SimpleNamespace(database=database)
    with patch.object(desktop_indexer, 'connect', capture):
        try:
            manager._pending(library_id, names)
        except CapturedQuery:
            pass
    assert captured
    return captured['statement'], captured['parameters']


def main():
    databases = [Path('F:/SFX-Scan-Isolated-QA/full-library-54969c737c/run/data/app.sqlite3'), Path('F:/SFX-Desk-Personal/data/app.sqlite3')]
    report = {'scope': 'Read-only exact pending-batch SQL; no audio inference or production writes; warm connections; not whole-ingestion speed', 'runs': []}
    for database in databases:
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
            library_id = connection.execute("SELECT id FROM libraries WHERE name='Epic Stock'").fetchone()[0]
            paths = [row[0] for row in connection.execute('SELECT path FROM audio_files WHERE library_id=? ORDER BY path', (library_id,))]
            times = {'before': [], 'after': []}
            plans = {}
            for offset in (0, 3200, 9600, 16000, 24000, 32000, 37000):
                statement, parameters = pending_query(database, library_id, paths[offset:offset + 32])
                old = statement.replace('audio_files a INDEXED BY sqlite_autoindex_audio_files_1', 'audio_files a')
                expected = connection.execute(old, parameters).fetchall()
                assert connection.execute(statement, parameters).fetchall() == expected
                for repeat in range(4):
                    order = [('before', old), ('after', statement)] if repeat % 2 == 0 else [('after', statement), ('before', old)]
                    for name, query in order:
                        start = time.perf_counter()
                        actual = connection.execute(query, parameters).fetchall()
                        times[name].append(time.perf_counter() - start)
                        assert actual == expected
                        plans[name] = [row[3] for row in connection.execute('EXPLAIN QUERY PLAN ' + query, parameters)]
            report['runs'].append({'database': str(database), 'files': connection.execute('SELECT count(*) FROM audio_files').fetchone()[0], 'samplesPerVariant': len(times['before']), 'medianSeconds': {name: statistics.median(values) for name, values in times.items()}, 'meanSeconds': {name: statistics.mean(values) for name, values in times.items()}, 'plans': plans, 'resultParity': True})
    destination = Path(__file__).resolve().parents[1] / 'reports/pending-query-scale-20261010.json'
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

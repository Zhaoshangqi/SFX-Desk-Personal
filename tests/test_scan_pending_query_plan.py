from contextlib import contextmanager

import pytest

from test_index_progress import fixture, run_scan
from test_scan_pipeline import populate
from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.desktop_store import connect


@pytest.mark.parametrize('bounded', [True, False])
def test_pending_batch_uses_path_lookup_without_changing_results(fixture, monkeypatch, bounded):
    service, source, calls = fixture
    populate(source, 70)
    job = run_scan(service, source)
    paths = sorted(source.iterdir())[:32]
    with connect(service.database) as connection:
        connection.execute('UPDATE audio_files SET available=0 WHERE path=?', (str(paths[0]),))
    plans = []
    statements = []

    class InspectConnection:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, statement, parameters=()):
            if statement.startswith('SELECT a.id,a.path,a.size_bytes'):
                statements.append(statement)
                plans.extend(row[3] for row in self.connection.execute('EXPLAIN QUERY PLAN ' + statement, parameters))
            return self.connection.execute(statement, parameters)

    @contextmanager
    def inspected(database):
        with connect(database) as connection:
            yield InspectConnection(connection)

    monkeypatch.setattr(indexer, 'connect', inspected)
    monkeypatch.setattr(service.jobs, '_yield_to_search', lambda *args: None)
    selected = paths + [paths[1], source / 'missing.wav'] if bounded else None
    pending, ucs_only = service.jobs._pending(job['library_id'], selected)
    assert pending == ucs_only == []
    expected = 31 if bounded else 69
    for stage in ('vectors', 'ucs'):
        assert service.jobs.progress.value[stage]['reused'] == expected
        assert service.jobs.progress.value[stage]['total'] == expected
    assert len(statements) == 1
    if bounded:
        assert not any('SEARCH a USING INDEX idx_audio_files_available' in plan for plan in plans)
        assert any('SEARCH a USING INDEX sqlite_autoindex_audio_files_1 (path=?)' in plan for plan in plans)
    else:
        assert 'INDEXED BY sqlite_autoindex_audio_files_1' not in statements[0]

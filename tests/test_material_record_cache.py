import pytest
import sqlite3

from test_desktop_service import service
from test_desktop_store import fixture_store
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.search_tree import catalog_read
from sfx_model_kit.material_record_cache import MaterialRecordCache


def all_ids(connection):
    return [row[0] for row in connection.execute('SELECT id FROM audio_files ORDER BY id')]


def test_prepared_records_match_sql_and_are_independent(service):
    with catalog_read(service.database) as connection:
        ids = all_ids(connection)
        expected = service._records(connection, ids)
        assert service.material_records.prepare(connection)
        statements = []
        connection.set_trace_callback(statements.append)
        actual = service._records(connection, ids)
        assert actual == expected
        assert not any('JOIN audio_details' in sql for sql in statements)
        actual[ids[0]]['fileName'] = 'mutated'
        assert service._records(connection, ids) == expected


def test_favorites_are_live_without_invalidating_materials(service):
    with catalog_read(service.database) as connection:
        ids = all_ids(connection)
        assert service.material_records.prepare(connection)
    with connect(service.database) as connection:
        connection.execute('INSERT INTO favorites(file_id) VALUES(?)', (ids[0],))
    with catalog_read(service.database) as connection:
        assert service.material_records.get(connection, ids) is not None
        assert service._records(connection, ids)[ids[0]]['favorite'] is True


@pytest.mark.parametrize('statement', [
    "UPDATE audio_details SET description='changed' WHERE file_id=?",
    "UPDATE audio_files SET file_name='changed.wav' WHERE id=?",
    'DELETE FROM audio_files WHERE id=?',
])
def test_changed_catalog_falls_back(service, statement):
    with catalog_read(service.database) as connection:
        ids = all_ids(connection)
        assert service.material_records.prepare(connection)
    with connect(service.database) as connection:
        connection.execute(statement, (ids[0],))
    with catalog_read(service.database) as connection:
        assert service.material_records.get(connection, ids) is None
        expected = service._records(connection, ids)
        service.material_records.clear()
        assert service._records(connection, ids) == expected


def test_budget_and_cancel_never_publish_partial_cache(service):
    cache = service.material_records
    with catalog_read(service.database) as connection:
        cache.max_bytes = 1
        assert not cache.prepare(connection)
        assert cache.get(connection, all_ids(connection)) is None
        cache.max_bytes = 1024 * 1024
        def cancel():
            raise RuntimeError('cancel preparation')
        with pytest.raises(RuntimeError, match='cancel preparation'):
            cache.prepare(connection, checkpoint=cancel)
        assert cache.get(connection, all_ids(connection)) is None
        cache.max_rows = 1
        assert not cache.prepare(connection)


def test_unpinned_and_shadowed_catalogs_are_not_cached(service):
    with connect(service.database) as connection:
        assert not service.material_records.prepare(connection)
        connection.execute('BEGIN')
        assert service.material_records.prepare(connection)
        connection.execute('CREATE TEMP TABLE audio_files(id INTEGER)')
        assert service.material_records.get(connection, []) is None


def test_clear_during_prepare_and_close_prevent_publication(service):
    cache = service.material_records
    with catalog_read(service.database) as connection:
        assert not cache.prepare(connection, checkpoint=cache.clear)
        assert cache.prepare(connection)
        cache.close()
        assert cache.get(connection, all_ids(connection)) is None
        assert not cache.prepare(connection)


def test_expensive_material_preparation_is_not_enabled_by_default(service, monkeypatch):
    monkeypatch.delenv('SFX_PREPARE_MATERIAL_RECORDS', raising=False)
    monkeypatch.setattr(service.material_records, 'prepare', lambda *args, **kwargs: pytest.fail('experimental preparation enabled'))
    service._warm_search_catalog()
    assert service.material_records.retained_rows == 0


def test_restart_restores_without_reading_source_rows(service, tmp_path):
    path = tmp_path / 'records.sqlite3'
    first = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        ids = all_ids(connection)
        assert first.prepare(connection)
        expected = first.get(connection, ids)
    first.close()
    second = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        def authorize(action, table, *unused):
            return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table in ('audio_files', 'audio_details') else sqlite3.SQLITE_OK
        connection.set_authorizer(authorize)
        assert second.prepare(connection, restore_only=True)
        assert second.get(connection, ids) == expected


def test_missing_or_changed_restart_never_rebuilds_on_startup(service, tmp_path):
    path = tmp_path / 'records.sqlite3'
    first = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        assert not first.prepare(connection, restore_only=True)
        assert first.prepare(connection)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET file_name='new.wav'")
    second = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        assert not second.prepare(connection, restore_only=True)
        assert second.get(connection, all_ids(connection)) is None


def test_corrupted_restart_and_memory_limit_fall_back(service, tmp_path):
    path = tmp_path / 'records.sqlite3'
    first = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        assert first.prepare(connection)
    small = MaterialRecordCache(service.database, restart_path=path, max_bytes=1)
    with catalog_read(service.database) as connection:
        assert not small.prepare(connection, restore_only=True)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE entries SET payload=x'000102'")
    second = MaterialRecordCache(service.database, restart_path=path)
    with catalog_read(service.database) as connection:
        assert not second.prepare(connection, restore_only=True)


def test_scan_preparation_yields_and_cache_failure_does_not_fail_scan(service, monkeypatch):
    from types import SimpleNamespace
    from sfx_model_kit.desktop_indexer import ScanInterrupted

    manager = service.jobs
    stages, checks = [], []
    manager.progress = SimpleNamespace(stage=lambda *args, **kwargs: stages.append(args[0]))
    monkeypatch.setenv('SFX_PREPARE_MATERIAL_RECORDS', '1')
    monkeypatch.setattr(manager, '_yield_to_search', lambda job: checks.append(job))
    manager._prepare_list_index('test-job')
    assert checks and set(checks) == {'test-job'}
    assert stages == ['saving']
    assert service.material_records.retained_rows > 0
    def broken(*args, **kwargs):
        raise OSError('cache volume unavailable')
    monkeypatch.setattr(service.material_records, 'prepare', broken)
    manager._prepare_list_index('test-job')
    def cancelled(*args, **kwargs):
        raise ScanInterrupted()
    monkeypatch.setattr(service.material_records, 'prepare', cancelled)
    with pytest.raises(ScanInterrupted):
        manager._prepare_list_index('test-job')


def test_empty_cache_still_respects_retained_memory_budget(service):
    with connect(service.database) as connection:
        connection.execute('DELETE FROM audio_files')
    small = MaterialRecordCache(service.database, max_bytes=1)
    with catalog_read(service.database) as connection:
        assert not small.prepare(connection)
        assert small.retained_bytes == 0


@pytest.mark.parametrize('payload', [b'bad', b'SFXROWS1' + b'\xff' * 8, b'SFXROWS1' + b'\x00' * 8 + b'trailing'])
def test_valid_digest_with_invalid_framing_is_rejected(service, tmp_path, payload):
    cache = MaterialRecordCache(service.database, restart_path=tmp_path / 'records.sqlite3')
    with catalog_read(service.database) as connection:
        cache.restart.put(cache._restart_key(cache._binding(connection)), payload)
        assert not cache.prepare(connection, restore_only=True)
        assert cache.get(connection, all_ids(connection)) is None

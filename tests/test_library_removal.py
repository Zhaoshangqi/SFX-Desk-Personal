import threading
import json
from pathlib import Path

import pytest
import numpy as np

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_large_cleanup_receipts_are_bounded_and_exclude_unneeded_metadata():
    from sfx_model_kit.library_removal import cleanup_receipts
    generations = [dict(id=str(index), matrix_path='E:/' + 'path/' * 100, ids_path='E:/ids', irrelevant='x' * 5000) for index in range(1500)]
    receipts = cleanup_receipts('library', generations)
    assert len(receipts) > 1
    assert all(len(receipt.encode('utf8')) <= 262144 for receipt in receipts)
    entries = [entry for receipt in receipts for entry in json.loads(receipt)['generations']]
    assert len(entries) == len(generations)
    assert all(set(entry) == {'id', 'matrix_path', 'ids_path'} for entry in entries)


def test_remove_library_preserves_audio_and_other_library(service, tmp_path):
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        paths = []
        for file_id, name in connection.execute('SELECT id,file_name FROM audio_files').fetchall():
            original = tmp_path / name
            original.write_bytes(b'original audio')
            paths.append(str(original))
            connection.execute('UPDATE audio_files SET path=?,parent_path=? WHERE id=?', (str(original), str(tmp_path), file_id))
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('other','Other','E:/other','now','now')")
    originals = {path: Path(path).read_bytes() for path in paths if Path(path).is_file()}
    with connect(service.database) as connection:
        vectors = [Path(row[0]) for row in connection.execute('SELECT matrix_path FROM vector_generations')]
    group = service.save_workspace(name='Only this library', library_ids=[library])['workspaces'][0]
    service.select_workspace(workspace_id=group['id'])
    service.search(query='', limit=200)
    result = service.dispatch('remove_library', dict(library_id=library))
    assert result['removed'] is True
    assert result['cleanupWarnings'] == []
    assert all(not path.exists() for path in vectors)
    assert service.list_workspaces() == {'workspaces': [{**group, 'libraryIds': []}], 'activeId': group['id']}
    with connect(service.database) as connection:
        assert [row[0] for row in connection.execute('SELECT id FROM libraries')] == ['other']
        assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] == 0
        assert connection.execute('SELECT count(*) FROM vector_generations').fetchone()[0] == 0
        assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
    assert {path: Path(path).read_bytes() for path in originals} == originals
    assert service.search(query='')['total'] == 0
    assert METHOD_LANES['remove_library'] == 'query'


def test_removal_is_atomic_if_workspace_state_is_corrupt(service):
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        connection.execute("INSERT INTO app_settings VALUES('library_workspaces_v1','broken','now')")
    with pytest.raises(ValueError):
        service.remove_library(library_id=library)
    with connect(service.database) as connection:
        assert connection.execute('SELECT 1 FROM libraries WHERE id=?', (library,)).fetchone()
        assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] > 0


def test_missing_library_does_not_remove_anything(service):
    with pytest.raises(ValueError):
        service.remove_library(library_id='../elsewhere')
    with connect(service.database) as connection:
        assert connection.execute('SELECT count(*) FROM libraries').fetchone()[0] == 1


def test_stubborn_scan_is_cancelled_but_library_is_not_deleted(service, monkeypatch):
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('running',?,'indexing','now')", (library,))
    class StubbornThread:
        def is_alive(self):
            return True

        def join(self, timeout):
            pass
    service.jobs.thread = StubbornThread()
    service.jobs.active_job_id = 'running'
    try:
        with pytest.raises(ValueError, match='停止'):
            service.remove_library(library_id=library)
        assert service.jobs.requested_action == 'cancel'
        with connect(service.database) as connection:
            assert connection.execute('SELECT 1 FROM libraries WHERE id=?', (library,)).fetchone()
    finally:
        service.jobs.thread = None


def test_running_scan_exits_before_library_is_removed(service, tmp_path, monkeypatch):
    root = tmp_path / 'audio-originals'
    root.mkdir()
    source = root / 'keep.wav'
    source.write_bytes(b'original-audio')
    entered = threading.Event()
    def discover(job_id, library_id, root_path):
        entered.set()
        while True:
            service.jobs._check(job_id)
            service.jobs.requested_stop.wait(.01)
    monkeypatch.setattr(service.jobs, '_discover', discover)
    task = service.jobs.start(root=str(root))
    assert entered.wait(2)
    assert service.remove_library(library_id=task['libraryId'])['removed']
    assert not service.jobs.thread.is_alive()
    assert source.read_bytes() == b'original-audio'
    with connect(service.database) as connection:
        assert connection.execute('SELECT count(*) FROM libraries').fetchone()[0] == 1
        assert connection.execute('SELECT 1 FROM ai_jobs WHERE id=?', (task['jobId'],)).fetchone() is None


def test_foreign_vector_path_is_not_deleted(service, tmp_path):
    unrelated = tmp_path / 'external-original.bin'
    unrelated.write_bytes(b'never-delete')
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        connection.execute('UPDATE vector_generations SET matrix_path=?', (str(unrelated),))
    result = service.remove_library(library_id=library)
    assert result['removed'] and result['cleanupWarnings']
    assert unrelated.read_bytes() == b'never-delete'


def test_paused_scan_can_be_cancelled_without_losing_catalog(service):
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        count = connection.execute('SELECT count(*) FROM audio_files').fetchone()[0]
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('paused',?,'paused','now')", (library,))
    service.dispatch('control_job', dict(job_id='paused', action='cancel'))
    with connect(service.database) as connection:
        assert connection.execute("SELECT state FROM ai_jobs WHERE id='paused'").fetchone()[0] == 'cancelled'
        assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] == count


def test_removal_releases_ann_mapping_and_deletes_import_artifacts(service):
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        matrix = Path(connection.execute('SELECT matrix_path FROM vector_generations').fetchone()[0])
    service.ann_preview._cache.matrices['held'] = np.memmap(matrix, dtype='<f4', mode='r')
    result = service.remove_library(library_id=library)
    assert result['cleanupWarnings'] == []
    for name in ('vectors.bin', 'local_ids.json', 'soundseeker.db', 'ids.txt', 'meta.json', 'manifest.json'):
        assert not (matrix.parent / name).exists()


def test_locked_index_cleanup_is_recorded_and_retryable(service, monkeypatch):
    from sfx_model_kit.library_removal import retry_cleanup
    with connect(service.database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        matrix = Path(connection.execute('SELECT matrix_path FROM vector_generations').fetchone()[0])
    original = Path.unlink
    def locked(path, *args, **kwargs):
        if path == matrix:
            raise PermissionError('file in use')
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', locked)
        result = service.remove_library(library_id=library)
    assert result['removed'] and result['cleanupWarnings']
    assert matrix.exists()
    assert retry_cleanup(service.database, service.data_root) == []
    assert not matrix.exists()
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM app_settings WHERE key GLOB 'removed_library_cleanup:*'").fetchone()[0] == 0

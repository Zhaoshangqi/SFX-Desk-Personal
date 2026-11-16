import threading
import time

import pytest

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.source_io import SourceIOPool


def test_pause_allows_bounded_commit_validation_without_clearing_cancel(tmp_path, monkeypatch):
    path = tmp_path / 'source.wav'
    path.write_bytes(b'valid identity')
    manager = object.__new__(indexer.IndexManager)
    manager.stop = threading.Event()
    manager.requested_stop = threading.Event()
    manager.active_job_id = 'job'
    monkeypatch.setattr(indexer, 'network_path', lambda path: True)
    with SourceIOPool(timeout=10) as pool:
        manager._source_io = pool
        manager._stat_source(path)
        manager.requested_stop.set()
        with pytest.raises(indexer.ScanInterrupted):
            manager._stat_source(path)
        with manager._commit_grace():
            assert manager._stat_source(path).st_size == len(b'valid identity')
        assert manager.requested_stop.is_set()
        with pytest.raises(indexer.ScanInterrupted):
            manager._stat_source(path)


def test_commit_grace_expires_and_kills_a_blocked_network_helper(tmp_path, monkeypatch):
    import sys
    manager = object.__new__(indexer.IndexManager)
    manager.stop = threading.Event()
    manager.requested_stop = threading.Event()
    manager.requested_stop.set()
    manager.active_job_id = 'job'
    monkeypatch.setattr(indexer, 'network_path', lambda path: True)
    monkeypatch.setattr('sfx_model_kit.source_io.isolated_command',
                        lambda *args: [sys.executable, '-B', '-c', 'import time;time.sleep(60)'])
    with SourceIOPool(timeout=60) as pool:
        manager._source_io = pool
        started = time.monotonic()
        with pytest.raises(indexer.ScanInterrupted), manager._commit_grace():
            manager._stat_source(tmp_path)
        assert time.monotonic() - started < 5
        assert manager.requested_stop.is_set()
        assert all(client.process.poll() is not None for client in pool.clients.values())

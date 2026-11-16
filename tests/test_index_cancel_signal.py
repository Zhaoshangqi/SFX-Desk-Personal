from contextlib import contextmanager
from types import SimpleNamespace
import threading

import pytest

from sfx_model_kit import desktop_indexer
from sfx_model_kit.desktop_store import connect
from test_index_compaction import store
from test_vector_search_contract import catalog


def manager():
    instance = desktop_indexer.IndexManager.__new__(desktop_indexer.IndexManager)
    instance.stop = threading.Event()
    instance.requested_stop = threading.Event()
    instance.active_job_id = "current"
    instance.control_lock = threading.Lock()
    instance.service = SimpleNamespace(database="unused")
    return instance


def test_cancel_signal_does_not_open_database(monkeypatch):
    instance = manager()
    monkeypatch.setattr(desktop_indexer, "connect", lambda database: pytest.fail("Cancellation must not acquire database locks"))
    instance._check_signal("current")
    instance.requested_stop.set()
    with pytest.raises(desktop_indexer.ScanInterrupted):
        instance._check_signal("current")
    instance._check_signal("other")
    instance.stop.set()
    with pytest.raises(desktop_indexer.ScanInterrupted):
        instance._check_signal("other")


def test_pause_signals_before_waiting_for_database_writer(monkeypatch):
    instance = manager()

    @contextmanager
    def connection(database):
        assert instance.requested_stop.is_set()
        yield SimpleNamespace(execute=lambda *args: None)

    monkeypatch.setattr(desktop_indexer, "connect", connection)
    assert instance.control("current", "pause") == {"jobId": "current", "action": "pause"}


def test_cancel_survives_worker_finalizing_before_control_database_update(store, monkeypatch):
    database, root = store
    instance = manager()
    instance.service = SimpleNamespace(database=database, data_root=root)
    instance.blocked_paths = set()
    instance.progress = SimpleNamespace(stage=lambda *args, **kwargs: None)
    instance._discover = lambda *args: (_ for _ in ()).throw(desktop_indexer.ScanInterrupted())
    with connect(database) as connection:
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('current','library','indexing','now')")
    triggered = False

    @contextmanager
    def race(path):
        nonlocal triggered
        if not triggered:
            triggered = True
            instance._run("current", "library", root)
        with connect(path) as connection:
            yield connection

    monkeypatch.setattr(desktop_indexer, "connect", race)
    instance.control("current", "cancel")
    with connect(database) as connection:
        assert connection.execute("SELECT state FROM ai_jobs WHERE id='current'").fetchone()[0] == "cancelled"
        assert connection.execute("SELECT status FROM libraries WHERE id='library'").fetchone()[0] == "cancelled"


def test_late_cancel_promotes_already_finalized_pause(store):
    database, root = store
    instance = manager()
    instance.service = SimpleNamespace(database=database, data_root=root)
    with connect(database) as connection:
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('current','library','paused','now')")
        connection.execute("UPDATE libraries SET status='paused' WHERE id='library'")
    instance.control("current", "cancel")
    with connect(database) as connection:
        assert connection.execute("SELECT state FROM ai_jobs WHERE id='current'").fetchone()[0] == "cancelled"
        assert connection.execute("SELECT status FROM libraries WHERE id='library'").fetchone()[0] == "cancelled"

import hashlib
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_history import history, history_module, history_paths


def test_reserved_prefix_lookalike_trigger_cannot_fabricate_durable_acceptance(history_module, history_paths):
    database, journal = history_paths
    original = history_module.SearchHistory(database, journal)
    original.close()
    with closing(sqlite3.connect(journal)) as connection:
        connection.execute(
            "CREATE TRIGGER sqlitex_ignore_history BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(IGNORE); END"
        )
    try:
        reopened = history_module.SearchHistory(database, journal)
    except history_module.HistoryUnavailable:
        return
    try:
        accepted = reopened.enqueue({"query": "must really be durable"})
        observed = reopened.receipt(accepted["receiptId"])
    finally:
        reopened.close()
    pytest.fail(
        f"Unsupported trigger was not rejected: acceptance={accepted}; durable readback={observed}"
    )


def test_facets_keep_latest_timestamp_across_query_modes(service):
    with closing(sqlite3.connect(service.database)) as connection:
        connection.executemany(
            "INSERT INTO search_history(query,mode,used_at) VALUES(?,?,?)",
            [
                ("metal", "keyword", "2026-09-08T03:00:00.000000+00:00"),
                ("wind", "keyword", "2026-09-08T02:00:00.000000+00:00"),
                ("metal", "semantic", "2026-09-08T01:00:00.000000+00:00"),
            ],
        )
        connection.commit()
    assert service.facets()["history"] == ["metal", "wind"]


def test_close_reports_admission_still_before_journal_commit_and_restart_recovers_it(history_module, history_paths, monkeypatch):
    instance = history_module.SearchHistory(*history_paths)
    entered = threading.Event()
    release = threading.Event()
    original_serialize = history_module._serialize

    def held_serialize(options):
        result = original_serialize(options)
        entered.set()
        assert release.wait(5)
        return result

    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as executor:
            patch.setattr(history_module, "_serialize", held_serialize)
            future = executor.submit(instance.enqueue, {"query": "already admitted"})
            try:
                assert entered.wait(3)
                report = instance.close(timeout=0)
                assert report["admissionClosed"] is True
                assert report["in_flight"] is True
                assert report["drained"] is False
                assert report["durable_deferred"] == 0
            finally:
                release.set()
            accepted = future.result(timeout=3)
        assert accepted["durable"] is True
        assert instance.receipt(accepted["receiptId"])["state"] == "pending"
        report = instance.close(timeout=0)
        assert report["durable_deferred"] == 1
        assert report["in_flight"] is False
    finally:
        release.set()
        instance.close(timeout=0)
    reopened = history_module.SearchHistory(*history_paths)
    try:
        assert reopened.flush(timeout=3)["drained"] is True
        assert reopened.receipt(accepted["receiptId"])["state"] == "committed"
    finally:
        reopened.close()


def test_selective_retry_preserves_other_failed_events_and_frozen_timestamps(history, history_paths, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(history, "_start_projector", lambda: None)
        first = history.enqueue({"query": "retry this"})
        second = history.enqueue({"query": "leave failed"})
        with closing(sqlite3.connect(history_paths[1])) as connection:
            connection.execute("UPDATE events SET state='failed',error='review fault'")
            connection.commit()
    history.retry([first["receiptId"], first["receiptId"]])
    result = history.flush(timeout=3)
    assert result["committed"] == 1
    assert result["failed"] == 1
    assert result["durable_deferred"] == 1
    assert history.receipt(first["receiptId"])["usedAt"] == first["usedAt"]
    assert history.receipt(second["receiptId"])["state"] == "failed"
    assert history.receipt(second["receiptId"])["usedAt"] == second["usedAt"]


def test_unowned_future_wal_is_rejected_without_checkpoint(history_module, history_paths, monkeypatch):
    monkeypatch.setattr(history_module.SearchHistory, "_start_projector", lambda self: None)
    instance = history_module.SearchHistory(*history_paths)
    journal = history_paths[1]
    subprocess.run([sys.executable, "-c", (
        "import sqlite3,os,sys; connection=sqlite3.connect(sys.argv[1]); "
        "connection.execute('PRAGMA wal_autocheckpoint=0'); "
        "connection.execute('PRAGMA user_version=999'); connection.commit(); os._exit(0)"
    ), str(journal)], check=True, timeout=15)
    wal = journal.with_name(journal.name + "-wal")
    before = (journal.read_bytes(), wal.read_bytes())
    try:
        with pytest.raises(history_module.HistoryUnavailable):
            instance.enqueue({"query": "must not checkpoint unknown schema"})
        assert wal.exists()
        assert (journal.read_bytes(), wal.read_bytes()) == before
    finally:
        instance.close(timeout=0)


def test_future_wal_identity_is_rejected_during_status_without_rewriting_bytes(history_module, history_paths):
    database, journal = history_paths
    instance = history_module.SearchHistory(database, journal)
    try:
        with closing(sqlite3.connect(journal)) as writer:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("PRAGMA user_version=999")
            writer.commit()
            wal = journal.with_name(journal.name + "-wal")
            before = (journal.read_bytes(), wal.read_bytes())
            with pytest.raises(history_module.HistoryUnavailable):
                instance.status()
            assert (journal.read_bytes(), wal.read_bytes()) == before
            with pytest.raises(history_module.HistoryUnavailable):
                instance.enqueue({"query": "must not write future schema"})
            assert (journal.read_bytes(), wal.read_bytes()) == before
    finally:
        instance.close(timeout=0)


@pytest.mark.parametrize("mutation", ["future_version", "unsupported_trigger"])
@pytest.mark.parametrize("validation_boundary", [1, 2])
def test_journal_identity_cannot_change_between_validation_and_acceptance_transaction(history_module, history_paths, monkeypatch, mutation, validation_boundary):
    database, journal = history_paths
    instance = history_module.SearchHistory(database, journal)
    original_validate = instance._validate_identity
    validation_calls = []
    future_bytes = []
    upgrade_blocked = []
    wal = journal.with_name(journal.name + "-wal")
    try:
        with closing(sqlite3.connect(journal, timeout=0.05)) as upgrader, monkeypatch.context() as patch:
            upgrader.execute("PRAGMA wal_autocheckpoint=0")

            def upgrade_after_validation(connection):
                original_validate(connection)
                validation_calls.append(connection)
                if len(validation_calls) == validation_boundary:
                    try:
                        statement = "PRAGMA user_version=999" if mutation == "future_version" else (
                            "CREATE TRIGGER review_ignore_history BEFORE INSERT ON events "
                            "BEGIN SELECT RAISE(IGNORE); END"
                        )
                        upgrader.execute(statement)
                        upgrader.commit()
                    except sqlite3.OperationalError as error:
                        assert "locked" in str(error).lower()
                        upgrader.rollback()
                        upgrade_blocked.append(True)
                        return
                    future_bytes.append(tuple(hashlib.sha256(path.read_bytes()).hexdigest() for path in (journal, wal)))

            patch.setattr(instance, "_validate_identity", upgrade_after_validation)
            patch.setattr(instance, "_start_projector", lambda: None)
            accepted = None
            try:
                accepted = instance.enqueue({"query": "must not enter upgraded journal"})
            except history_module.HistoryUnavailable:
                pass
            if upgrade_blocked:
                assert upgrader.execute("PRAGMA user_version").fetchone()[0] == 1
                assert accepted is not None and accepted["durable"] is True
                return
            assert future_bytes, "The fixture must reach the validation/transaction boundary"
            assert tuple(hashlib.sha256(path.read_bytes()).hexdigest() for path in (journal, wal)) == future_bytes[0], (
                f"An upgraded journal was written after validation; returned acceptance={accepted}"
            )
            assert accepted is None
    finally:
        instance.close(timeout=0)


def test_close_does_not_report_drained_after_commit_succeeds_but_count_read_fails(history_module, history_paths, monkeypatch):
    instance = history_module.SearchHistory(*history_paths)
    try:
        def fail_count_read(connection):
            raise sqlite3.OperationalError("injected post-commit count read failure")

        with monkeypatch.context() as patch:
            patch.setattr(instance, "_refresh_counts", fail_count_read)
            with pytest.raises(history_module.HistoryUnavailable):
                instance.enqueue({"query": "committed outbox but lost response"})
        with closing(sqlite3.connect(history_paths[1])) as observer:
            outstanding = observer.execute("SELECT count(*) FROM events WHERE state='pending'").fetchone()[0]
        assert outstanding == 1
        report = instance.close(timeout=0)
        assert report["drained"] is False, f"Journal has {outstanding} durable pending event but close reports {report}"
    finally:
        instance.close(timeout=0)

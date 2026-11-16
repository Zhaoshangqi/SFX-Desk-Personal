import importlib
import importlib.util
import json
import shutil
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest


@pytest.mark.parametrize("write", [False, True])
def test_journal_operation_preserves_readonly_guard(history_module, history_paths, monkeypatch, write):
    monkeypatch.setattr(history_module.SearchHistory, "_start_projector", lambda self: None)
    instance = history_module.SearchHistory(*history_paths)
    original_connect = sqlite3.connect
    opened = []

    def connect(*args, **kwargs):
        opened.append(args[0])
        return original_connect(*args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", connect)
            with instance._journal(write=write) as connection:
                assert connection.in_transaction
                assert connection.execute("PRAGMA synchronous").fetchone()[0] == 2
                assert connection.execute("SELECT count(*) FROM events").fetchone()[0] == 0
        expected = [history_paths[1].as_uri() + "?mode=ro"]
        if write:
            expected.append(history_paths[1].as_uri() + "?mode=rw")
        assert opened == expected
    finally:
        instance.close()


@pytest.mark.parametrize("write", [False, True])
def test_missing_journal_is_not_recreated(history_module, history_paths, monkeypatch, write):
    monkeypatch.setattr(history_module.SearchHistory, "_start_projector", lambda self: None)
    instance = history_module.SearchHistory(*history_paths)
    try:
        history_paths[1].unlink()
        with pytest.raises(history_module.HistoryUnavailable):
            with instance._journal(write=write):
                pytest.fail("Missing journal was admitted")
        assert not history_paths[1].exists()
    finally:
        instance.close()


@pytest.mark.parametrize("selection", ["all", "selected", "empty"])
def test_receipt_status_uses_one_batch_query(history_module, history_paths, monkeypatch, selection):
    monkeypatch.setattr(history_module.SearchHistory, "_start_projector", lambda self: None)
    instance = history_module.SearchHistory(*history_paths)
    try:
        accepted = [instance.enqueue({"query": f"sound {number}"}) for number in range(4)]
        unknown = str(uuid.uuid4())
        selected = [accepted[2]["receiptId"], unknown, accepted[0]["receiptId"], accepted[2]["receiptId"]]
        requested = None if selection == "all" else selected if selection == "selected" else []
        original_connect = sqlite3.connect
        statements = []

        def connect(*args, **kwargs):
            connection = original_connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with monkeypatch.context() as patch:
            patch.setattr(sqlite3, "connect", connect)
            result = instance.status(requested)
        assert result["pending"] == 4
        if selection == "all":
            assert result["receipts"] == list(reversed(accepted))
        elif selection == "selected":
            assert result["receipts"] == [accepted[2], {
                "receiptId": unknown, "state": "unknown", "durable": False, "usedAt": None, "error": None,
            }, accepted[0]]
        else:
            assert result["receipts"] == []
        event_reads = [statement for statement in statements if statement.startswith("SELECT * FROM events")]
        assert len(event_reads) == (0 if selection == "empty" else 1)
    finally:
        instance.close(timeout=0)


def test_history_core_is_available():
    assert importlib.util.find_spec("sfx_model_kit.search_history") is not None


@pytest.fixture
def history_module():
    return importlib.import_module("sfx_model_kit.search_history")


@pytest.fixture
def history_paths(tmp_path):
    database = tmp_path / "app.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE search_history (
                query TEXT NOT NULL, mode TEXT NOT NULL, used_at TEXT NOT NULL,
                PRIMARY KEY(query, mode));
            CREATE TABLE user_search_history (
                signature TEXT PRIMARY KEY, options_json TEXT NOT NULL, used_at TEXT NOT NULL);
        """)
    return database, tmp_path / "search-history.sqlite3"


@pytest.fixture
def history(history_module, history_paths):
    instance = history_module.SearchHistory(*history_paths)
    yield instance
    instance.close()


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate()


def rows(database, table):
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute(f"SELECT * FROM {table}").fetchall()


def test_acceptance_is_durable_immutable_and_independent_of_primary_writer(history, history_paths):
    database, journal = history_paths
    with closing(sqlite3.connect(database)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        options = {"query": " metal ", "mode": "keyword", "filters": {"tag": "impact"}}
        started = time.monotonic()
        accepted = history.enqueue(options)
        assert time.monotonic() - started < 0.3
        assert accepted["state"] == "pending"
        assert accepted["durable"] is True
        options["filters"]["tag"] = "changed"
        assert history.recent()[0]["options"]["filters"]["tag"] == "impact"
        assert history.recent()[0]["options"]["query"] == "metal"
        with closing(sqlite3.connect(journal)) as observer:
            assert observer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert observer.execute("SELECT receipt_id FROM events").fetchone()[0] == accepted["receiptId"]
        assert rows(database, "user_search_history") == []
        writer.rollback()
    assert history.flush()["drained"] is True
    assert history.receipt(accepted["receiptId"])["state"] == "committed"
    assert rows(database, "search_history")[0][2] == accepted["usedAt"]
    assert rows(database, "user_search_history")[0][2] == accepted["usedAt"]


def test_idempotency_conflicts_unknown_ids_and_status_shape(history):
    receipt_id = str(uuid.uuid4())
    accepted = history.enqueue({"query": " metal "}, receipt_id)
    repeated = history.enqueue({"query": "metal", "personalizationMode": "neutral"}, receipt_id)
    assert repeated["receiptId"] == receipt_id
    assert repeated["usedAt"] == accepted["usedAt"]
    with pytest.raises(ValueError, match="content|conflict"):
        history.enqueue({"query": "wood"}, receipt_id)
    unknown_id = str(uuid.uuid4())
    assert history.receipt(unknown_id) == {
        "receiptId": unknown_id, "state": "unknown", "durable": False, "usedAt": None, "error": None,
    }
    summary = history.status([receipt_id, unknown_id])
    assert set(summary) == {
        "version", "pending", "failed", "committed", "admissionClosed",
        "projectorRunning", "diagnostic", "receipts",
    }
    assert summary["version"] == 1
    assert len(summary["receipts"]) == 2
    assert all(event["state"] in ("pending", "failed") for event in history.status()["receipts"])
    assert "options" not in json.dumps(summary)


@pytest.mark.parametrize("options", [None, [], {"unexpected": True}, {"query": 3}, {"mode": "audio"}])
def test_invalid_options_are_not_accepted(history, options):
    with pytest.raises(ValueError):
        history.enqueue(options)
    assert history.status()["pending"] + history.status()["committed"] == 0


@pytest.mark.parametrize("receipt_id", [False, 2, "", "not-a-uuid", uuid.uuid4().hex])
def test_invalid_receipt_ids(history, receipt_id):
    with pytest.raises(ValueError):
        history.enqueue({}, receipt_id)
    with pytest.raises(ValueError):
        history.receipt(receipt_id)


def test_strict_query_and_timeout_arguments(history):
    for values in ("all", {}, ["invalid"], [str(uuid.uuid4())] * 513):
        with pytest.raises(ValueError):
            history.status(values)
        with pytest.raises(ValueError):
            history.retry(values)
    for limit in (-1, 31, True, 1.5):
        with pytest.raises(ValueError):
            history.recent(limit)
    for timeout in (-1, True, float("nan"), float("inf"), "2"):
        with pytest.raises(ValueError):
            history.flush(timeout)
        with pytest.raises(ValueError):
            history.close(timeout)
    assert history.status()["admissionClosed"] is False


def test_capacity_includes_failed_and_pending_without_eviction(history_module, history, history_paths, monkeypatch):
    monkeypatch.setattr(history, "_start_projector", lambda: None)
    accepted = [history.enqueue({"query": f"sound {number}"}) for number in range(256)]
    with pytest.raises(history_module.HistoryQueueFull):
        history.enqueue({"query": "overflow"})
    assert len(rows(history_paths[1], "events")) == 256
    assert history.enqueue({"query": "sound 0"}, accepted[0]["receiptId"])["durable"] is True
    with closing(sqlite3.connect(history_paths[1])) as connection:
        connection.execute("UPDATE events SET state='failed',error='test failure'")
        connection.commit()
    with pytest.raises(history_module.HistoryQueueFull):
        history.enqueue({"query": "overflow"})
    assert history.status()["failed"] == 256


def test_large_event_and_journal_writer_failure_reject_without_receipt(history_module, history, history_paths):
    with pytest.raises(ValueError, match="64|size|large"):
        history.enqueue({"filters": {"pathPrefix": "E:/" + "音" * 23000}})
    with closing(sqlite3.connect(history_paths[1])) as writer:
        writer.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        with pytest.raises(history_module.HistoryUnavailable):
            history.enqueue({"query": "blocked"})
        assert time.monotonic() - started < 0.3
        writer.rollback()
    assert history.status()["pending"] == 0


def test_recent_deduplicates_latest_and_limits_to_thirty(history, monkeypatch):
    monkeypatch.setattr(history, "_start_projector", lambda: None)
    first = history.enqueue({"query": "repeat"})
    for number in range(31):
        history.enqueue({"query": f"sound {number}"})
    latest = history.enqueue({"query": "repeat"})
    recent = history.recent()
    assert len(recent) == 30
    assert recent[0]["receiptId"] == latest["receiptId"]
    assert recent[0]["receiptId"] != first["receiptId"]
    assert len({event["signature"] for event in recent}) == 30
    recent[0]["options"]["query"] = "modified"
    assert history.recent(1)[0]["options"]["query"] == "repeat"
    assert history.recent(0) == []


def test_clock_rollback_and_reopen_use_main_and_journal_high_water(history_module, history_paths, monkeypatch):
    database, journal = history_paths
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("INSERT INTO search_history VALUES('future','keyword',?)", ("2090-01-01T00:00:00+00:00",))
        connection.commit()
    monkeypatch.setattr(history_module, "_utc_now", lambda: datetime(2000, 1, 1, tzinfo=timezone.utc))
    with_instance = history_module.SearchHistory(database, journal)
    first = with_instance.enqueue({"query": "first"})
    assert with_instance.close(timeout=10)["drained"] is True
    with closing(sqlite3.connect(journal)) as connection:
        connection.execute("DELETE FROM events")
        connection.commit()
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("DELETE FROM search_history")
        connection.execute("DELETE FROM user_search_history")
        connection.commit()
    reopened = history_module.SearchHistory(database, journal)
    try:
        second = reopened.enqueue({"query": "second"})
        third = reopened.enqueue({"query": "third"})
        assert "2090-01-01" in first["usedAt"]
        assert first["usedAt"] < second["usedAt"] < third["usedAt"]
    finally:
        reopened.close()


def test_failed_projection_is_atomic_durable_and_requires_manual_retry(history_module, history, history_paths):
    database, journal = history_paths
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TRIGGER refuse_history BEFORE INSERT ON user_search_history BEGIN SELECT RAISE(ABORT, 'refused'); END")
    accepted = history.enqueue({"query": "failure"})
    wait_until(lambda: history.receipt(accepted["receiptId"])["state"] == "failed")
    assert rows(database, "search_history") == []
    assert history.recent()[0]["state"] == "failed"
    closed = history.close()
    assert closed["drained"] is False
    assert closed["durable_deferred"] == 1
    assert closed["in_flight"] is False
    reopened = history_module.SearchHistory(database, journal)
    try:
        assert reopened.status()["failed"] == 1
        assert reopened.status()["projectorRunning"] is False
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("DROP TRIGGER refuse_history")
        reopened.retry([accepted["receiptId"]])
        flushed = reopened.flush(timeout=10)
        assert flushed["drained"] is True, flushed
        assert reopened.receipt(accepted["receiptId"])["usedAt"] == accepted["usedAt"]
    finally:
        reopened.close()


def test_busy_projection_has_finite_budget_and_idle_thread_exits(history, history_paths):
    with closing(sqlite3.connect(history_paths[0])) as writer:
        writer.execute("BEGIN IMMEDIATE")
        accepted = history.enqueue({"query": "busy"})
        wait_until(lambda: history.receipt(accepted["receiptId"])["state"] == "failed", timeout=5)
        wait_until(lambda: not history.status()["projectorRunning"])
        assert "lock" in history.receipt(accepted["receiptId"])["error"].lower()
        assert history.flush(0)["durable_deferred"] == 1
        writer.rollback()
    history.retry()
    assert history.flush()["drained"] is True
    wait_until(lambda: not history.status()["projectorRunning"])


def test_close_seals_admission_bounds_wait_and_reports_inflight(history_module, history, history_paths, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original = history._project

    def blocked(event):
        entered.set()
        assert release.wait(3)
        original(event)

    monkeypatch.setattr(history, "_project", blocked)
    accepted = history.enqueue({"query": "closing"})
    try:
        assert entered.wait(2)
        started = time.monotonic()
        result = history.close(0.01)
        assert time.monotonic() - started < 0.2
        assert result["drained"] is False
        assert result["durable_deferred"] == 1
        assert result["in_flight"] is True
        assert result["admissionClosed"] is True
        assert result["projectorStopped"] is False
        assert result["outcome"] == "in_flight"
        assert history.status()["admissionClosed"] is True
        with pytest.raises(history_module.HistoryUnavailable):
            history.enqueue({"query": "late"})
        with pytest.raises(history_module.HistoryUnavailable):
            history.retry()
    finally:
        release.set()
    wait_until(lambda: not history.status()["projectorRunning"])
    assert history.receipt(accepted["receiptId"])["durable"] is True


def test_direct_enqueue_close_race_never_loses_accepted_events(history_module, history_paths):
    instance = history_module.SearchHistory(*history_paths)
    barrier = threading.Barrier(9)
    accepted = []
    rejected = []

    def enqueue(number):
        barrier.wait()
        try:
            accepted.append(instance.enqueue({"query": f"race {number}"}))
        except history_module.HistoryUnavailable:
            rejected.append(number)

    workers = [threading.Thread(target=enqueue, args=(number,)) for number in range(8)]
    for worker in workers:
        worker.start()
    barrier.wait()
    instance.close(0)
    for worker in workers:
        worker.join(3)
        assert not worker.is_alive()
    instance.close()
    assert len(accepted) + len(rejected) == 8
    reopened = history_module.SearchHistory(*history_paths)
    try:
        assert reopened.flush()["drained"] is True
        for receipt in accepted:
            assert reopened.receipt(receipt["receiptId"])["state"] == "committed"
    finally:
        reopened.close()


@pytest.mark.parametrize("kind", ["future", "garbage", "unrelated", "broken_schema"])
def test_invalid_journal_is_fail_closed_without_main_ddl(history_module, history_paths, kind):
    database, journal = history_paths
    if kind == "garbage":
        journal.write_bytes(b"not a sqlite journal")
    else:
        with closing(sqlite3.connect(journal)) as connection:
            if kind == "future":
                connection.execute("PRAGMA user_version=999")
            elif kind == "unrelated":
                connection.execute("CREATE TABLE unrelated (value TEXT)")
            else:
                connection.execute("PRAGMA user_version=1")
    before = database.read_bytes()
    with pytest.raises(history_module.HistoryUnavailable):
        history_module.SearchHistory(database, journal)
    assert database.read_bytes() == before


def test_main_database_must_exist_and_journal_must_not_alias_it(history_module, history_paths):
    database, journal = history_paths
    with pytest.raises(history_module.HistoryUnavailable):
        history_module.SearchHistory(database, database)
    missing = database.with_name("missing.sqlite3")
    with pytest.raises(history_module.HistoryUnavailable):
        history_module.SearchHistory(missing, journal)
    assert not missing.exists()


@pytest.mark.parametrize("target", ["journal", "primary"])
def test_real_sqlite_commit_denial_never_reports_false_commit(history_module, history, history_paths, monkeypatch, target):
    original_connect = sqlite3.connect
    rejected_path = history_paths[1 if target == "journal" else 0].as_uri()
    observed_sync = []

    def connect_with_denied_commit(database, *arguments, **keywords):
        connection = original_connect(database, *arguments, **keywords)
        if str(database).startswith(rejected_path):
            def authorize(action, argument, extra, schema, source):
                if action == sqlite3.SQLITE_TRANSACTION and argument == "COMMIT":
                    observed_sync.append(connection.execute("PRAGMA synchronous").fetchone()[0])
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            connection.set_authorizer(authorize)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", connect_with_denied_commit)
        if target == "journal":
            with pytest.raises(history_module.HistoryUnavailable):
                history.enqueue({"query": "commit denied"})
        else:
            accepted = history.enqueue({"query": "commit denied"})
            wait_until(lambda: history.receipt(accepted["receiptId"])["state"] == "failed")
    assert observed_sync and set(observed_sync) == {2}
    assert rows(history_paths[0], "search_history") == []
    assert rows(history_paths[0], "user_search_history") == []
    if target == "journal":
        assert rows(history_paths[1], "events") == []


def test_acknowledgment_failure_retains_pending_without_busy_loop(history_module, history, history_paths, monkeypatch):
    original_acknowledge = history._acknowledge
    attempts = []

    def unavailable(event):
        attempts.append(event["receipt_id"])
        raise history_module.HistoryUnavailable("injected ack failure")

    monkeypatch.setattr(history, "_acknowledge", unavailable)
    accepted = history.enqueue({"query": "already projected"})
    wait_until(lambda: not history.status()["projectorRunning"])
    assert history.receipt(accepted["receiptId"])["state"] == "pending"
    assert len(rows(history_paths[0], "user_search_history")) == 1
    assert history.status()["diagnostic"]
    time.sleep(0.1)
    assert attempts == [accepted["receiptId"]]
    monkeypatch.setattr(history, "_acknowledge", original_acknowledge)
    history.retry()
    assert history.flush()["drained"] is True
    assert len(rows(history_paths[0], "user_search_history")) == 1


def test_projector_holds_no_journal_mutex_during_primary_io(history, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original_project = history._project

    def blocked(event):
        entered.set()
        assert release.wait(3)
        original_project(event)

    monkeypatch.setattr(history, "_project", blocked)
    history.enqueue({"query": "first"})
    try:
        assert entered.wait(2)
        started = time.monotonic()
        second = history.enqueue({"query": "second"})
        assert time.monotonic() - started < 0.3
        assert second["durable"] is True
        assert len(history.recent()) == 2
    finally:
        release.set()
    assert history.flush()["drained"] is True


def test_closed_admission_has_specific_nonretryable_error(history_module, history):
    history.close()
    with pytest.raises(history_module.HistoryClosed):
        history.enqueue({"query": "late"})
    with pytest.raises(history_module.HistoryClosed):
        history.retry()


def test_flush_recovers_unknown_counts_after_durable_commit(history_module, history, monkeypatch):
    def fail_count_read(connection):
        raise sqlite3.OperationalError("count read failed")

    with monkeypatch.context() as patch:
        patch.setattr(history, "_refresh_counts", fail_count_read)
        with pytest.raises(history_module.HistoryUnavailable):
            history.enqueue({"query": "unknown counts recovery"})
    assert history._counts_known is False
    result = history.flush(timeout=5)
    assert result["countsKnown"] is True and result["drained"] is True
    assert result["committed"] == 1


def test_one_second_primary_writer_hold_commits_automatically(history, history_paths):
    with closing(sqlite3.connect(history_paths[0])) as writer, ThreadPoolExecutor(max_workers=1) as executor:
        writer.execute("BEGIN IMMEDIATE")
        try:
            accepted = executor.submit(history.enqueue, {"query": "ordinary scan contention"}).result(timeout=2)
            assert writer.in_transaction
            time.sleep(1.0)
            assert history.receipt(accepted["receiptId"])["state"] == "pending"
        finally:
            writer.rollback()
    assert history.flush()["drained"] is True
    assert history.receipt(accepted["receiptId"])["state"] == "committed"


def test_default_status_discovers_unanswered_outstanding_receipts(history, monkeypatch):
    monkeypatch.setattr(history, "_start_projector", lambda: None)
    accepted = history.enqueue({"query": "response was lost"})
    assert history.status()["receipts"] == [accepted]
    assert history.status([])["receipts"] == []


def test_future_wal_journal_rejection_preserves_database_and_uncheckpointed_wal(history_module, history_paths, tmp_path):
    database, journal = history_paths
    source = tmp_path / "future-source.sqlite3"
    original = history_module.SearchHistory(database, source)
    original.close()
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA user_version=999")
        writer.commit()
        shutil.copyfile(source, journal)
        shutil.copyfile(str(source) + "-wal", str(journal) + "-wal")
        before_database = journal.read_bytes()
        before_wal = journal.with_name(journal.name + "-wal").read_bytes()
        with pytest.raises(history_module.HistoryUnavailable):
            history_module.SearchHistory(database, journal)
        assert journal.read_bytes() == before_database
        assert journal.with_name(journal.name + "-wal").read_bytes() == before_wal


def test_close_reports_complete_lifecycle_snapshot(history):
    result = history.close()
    assert result["outcome"] == "drained"
    assert result["admissionClosed"] is True
    assert result["projectorStopped"] is True
    assert result["pending"] == result["failed"] == result["committed"] == 0
    assert result["inFlight"] is False


def test_retiring_projector_cannot_clear_replacement_inflight(history, monkeypatch):
    first_projected = threading.Event()
    retire = threading.Event()
    retiring = threading.Event()
    second_entered = threading.Event()
    release_second = threading.Event()
    first_thread = []
    condition = history._condition
    original_project = history._project

    class PausingCondition:
        def __getattr__(self, name):
            return getattr(condition, name)

        def __enter__(self):
            return condition.__enter__()

        def __exit__(self, *arguments):
            finishing = history._thread is None or not getattr(history, "_running", True)
            result = condition.__exit__(*arguments)
            if first_thread and threading.current_thread() is first_thread[0] and finishing:
                retiring.set()
                assert retire.wait(3)
            return result

    def project(event):
        if json.loads(event["options_json"])["query"] == "first":
            assert first_projected.wait(3)
        else:
            second_entered.set()
            assert release_second.wait(3)
        original_project(event)

    monkeypatch.setattr(history, "_condition", PausingCondition())
    monkeypatch.setattr(history, "_project", project)
    history.enqueue({"query": "first"})
    first_thread.append(history._thread)
    first_projected.set()
    try:
        assert retiring.wait(2)
        history.enqueue({"query": "second"})
        assert second_entered.wait(2)
        retire.set()
        first_thread[0].join(2)
        result = history.close(0)
        assert result["in_flight"] is True
    finally:
        retire.set()
        release_second.set()
        history.close()


def test_replay_preserves_legacy_raw_rows_and_prunes_only_options_and_receipts(history, history_paths):
    database, journal = history_paths
    first = history.enqueue({"query": "repeat"})
    assert history.flush()["drained"] is True
    latest = history.enqueue({"query": "repeat"})
    assert history.flush()["drained"] is True
    with closing(sqlite3.connect(journal)) as connection:
        connection.execute("UPDATE events SET state='pending' WHERE receipt_id=?", (first["receiptId"],))
        connection.commit()
    history.retry()
    assert history.flush()["drained"] is True
    assert rows(database, "search_history")[0][2] == latest["usedAt"]
    assert rows(database, "user_search_history")[0][2] == latest["usedAt"]
    with closing(sqlite3.connect(database)) as connection:
        connection.executemany("INSERT INTO search_history VALUES(?,'keyword',?)",
                               [(f"item {number:03}", first["usedAt"]) for number in range(260)])
        connection.executemany("INSERT INTO user_search_history VALUES(?,?,?)",
                               [(f"signature {number:03}", "{}", first["usedAt"]) for number in range(260)])
        connection.commit()
        expected_raw = set(connection.execute("SELECT * FROM search_history"))
        expected_signatures = {row[0] for row in connection.execute("SELECT signature FROM user_search_history ORDER BY used_at DESC,signature ASC LIMIT 199")}
    with closing(sqlite3.connect(journal)) as connection:
        template = connection.execute("SELECT options_json,signature,used_at FROM events LIMIT 1").fetchone()
        connection.executemany("INSERT INTO events VALUES(?,?,?,?,'committed',NULL)",
                               [(str(uuid.uuid4()), *template) for number in range(254)])
        connection.commit()
        expiring = connection.execute("SELECT receipt_id FROM events ORDER BY used_at ASC,receipt_id DESC LIMIT 1").fetchone()[0]
    accepted = history.enqueue({"query": "newest"})
    assert history.flush(timeout=10)["drained"] is True
    assert len(rows(database, "search_history")) == 262
    assert len(rows(database, "user_search_history")) == 200
    assert expected_raw.issubset(set(rows(database, "search_history")))
    with closing(sqlite3.connect(journal)) as connection:
        signature = connection.execute("SELECT signature FROM events WHERE receipt_id=?", (accepted["receiptId"],)).fetchone()[0]
    assert {row[0] for row in rows(database, "user_search_history")} == expected_signatures | {signature}
    assert history.status()["committed"] == 256
    assert history.receipt(expiring)["state"] == "unknown"

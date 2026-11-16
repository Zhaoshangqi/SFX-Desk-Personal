from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import uuid

import pytest

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_search_returns_durable_receipt_without_waiting_for_primary_writer(service):
    writer = sqlite3.connect(service.database)
    executor = ThreadPoolExecutor(max_workers=1)
    writer.execute("BEGIN IMMEDIATE")
    try:
        future = executor.submit(service.search, "metal", mode="keyword")
        result = future.result(timeout=1)
        receipt = result["historyReceipt"]
        assert receipt["durable"] is True
        assert receipt["state"] == "pending"
        assert result["results"]
        assert service.dispatch("search_history_status", {"receipt_ids": [receipt["receiptId"]]})["pending"] == 1
        assert service.health()["searchHistory"]["pending"] == 1
        history = service.organization.summary()["searchHistory"]
        assert history[0]["historyState"] == "pending"
        assert history[0]["options"]["query"] == "metal"
        assert "metal" in service.facets()["history"]
    finally:
        writer.rollback()
        writer.close()
        executor.shutdown(wait=True)
    service.history.flush(timeout=3)
    assert service.history.receipt(receipt["receiptId"])["state"] == "committed"


def test_projection_failure_preserves_results_and_retryable_history(service):
    with connect(service.database) as connection:
        connection.execute("CREATE TRIGGER reject_history BEFORE INSERT ON user_search_history BEGIN SELECT RAISE(ABORT, 'projection rejected'); END")
    result = service.search("metal", mode="keyword")
    receipt = result["historyReceipt"]
    service.history.flush(timeout=3)
    failed = service.history.receipt(receipt["receiptId"])
    assert failed["state"] == "failed"
    assert failed["durable"] is True
    assert "projection rejected" in failed["error"]
    assert service.organization.summary()["searchHistory"][0]["historyState"] == "failed"
    with connect(service.database) as connection:
        assert not connection.execute("SELECT 1 FROM search_history WHERE query='metal'").fetchone()
        connection.execute("DROP TRIGGER reject_history")
    service.dispatch("retry_search_history", {"receipt_ids": [receipt["receiptId"]]})
    service.history.flush(timeout=3)
    committed = service.history.receipt(receipt["receiptId"])
    assert committed["state"] == "committed"
    assert committed["usedAt"] == receipt["usedAt"]
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM search_history WHERE query='metal'").fetchone()[0] == 1


def test_only_eligible_root_search_enqueues_and_page_refreshes_receipt(service):
    assert "historyReceipt" not in service.search()
    result = service.search("metal", mode="keyword", limit=1)
    service.history.flush(timeout=3)
    page = service.search(session_id=result["sessionId"], limit=1)
    assert page["historyReceipt"]["receiptId"] == result["historyReceipt"]["receiptId"]
    assert page["historyReceipt"]["state"] == "committed"
    refined = service.search("metal", mode="keyword", within_session=result["sessionId"])
    assert "historyReceipt" not in refined
    assert service.history.status()["committed"] == 1


def test_first_page_reuses_durable_admission_without_status_read(service, monkeypatch):
    original = service.history.receipt
    def unexpected_refresh(receipt_id):
        raise AssertionError('First response must not wait for another journal read')
    monkeypatch.setattr(service.history, 'receipt', unexpected_refresh)
    result = service.search('metal', mode='keyword', limit=1)
    accepted = result['historyReceipt']
    assert accepted['durable'] is True
    assert accepted['state'] == 'pending'
    assert result['results']
    monkeypatch.setattr(service.history, 'receipt', original)
    service.history.flush(timeout=3)
    page = service.search(session_id=result['sessionId'], limit=1)
    assert page['historyReceipt']['state'] == 'committed'
    assert page['historyReceipt']['receiptId'] == accepted['receiptId']
    assert accepted['state'] == 'pending'


def test_enqueue_failure_does_not_publish_a_new_search_snapshot(service, monkeypatch):
    before = list(service.search_sessions.snapshots)

    def unavailable(*args, **kwargs):
        raise OSError("history journal unavailable")

    monkeypatch.setattr(service.history, "enqueue", unavailable)
    with pytest.raises(OSError, match="history journal unavailable"):
        service.search("metal", mode="keyword")
    assert list(service.search_sessions.snapshots) == before


def test_snapshot_capacity_failure_does_not_accept_history(service):
    service.search_sessions.max_rows = 0
    with pytest.raises(ValueError, match="容量"):
        service.search("metal", mode="keyword")
    status = service.history.status()
    assert status["pending"] == status["failed"] == status["committed"] == 0


def test_cancelled_search_has_no_durable_history_event(service):
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("metal", mode="keyword")
    status = service.history.status()
    assert status["pending"] == status["failed"] == status["committed"] == 0


def test_direct_record_search_uses_same_receipt_and_close_gate(service):
    receipt_id = str(uuid.uuid4())
    options = {"query": "metal", "mode": "keyword"}
    receipt = service.organization.record_search(options, receipt_id=receipt_id)
    assert receipt["receiptId"] == receipt_id and receipt["durable"]
    again = service.organization.record_search(options, receipt_id=receipt_id)
    assert again["usedAt"] == receipt["usedAt"]
    service.history.close(timeout=3)
    with pytest.raises(Exception, match="clos|关闭"):
        service.organization.record_search({"query": "late"})


def test_history_closes_even_if_other_service_cleanup_raises(service, monkeypatch):
    def failed_close():
        raise RuntimeError("studio cleanup failure")

    with monkeypatch.context() as context:
        context.setattr(service.studio, "close", failed_close)
        with pytest.raises(RuntimeError, match="studio cleanup failure"):
            service.close()
    assert service.history.status()["admissionClosed"] is True


def test_successful_projection_stores_normalized_options_without_receipt_fields(service):
    result = service.search("metal", mode="keyword", filters={"extension": "wav"})
    service.history.flush(timeout=3)
    with connect(service.database) as connection:
        options = json.loads(connection.execute("SELECT options_json FROM user_search_history").fetchone()[0])
    assert options["query"] == "metal" and options["mode"] == "keyword"
    assert "historyReceipt" not in options
    assert service.history.receipt(result["historyReceipt"]["receiptId"])["state"] == "committed"


def test_facets_use_latest_timestamp_per_query_before_limiting(service):
    with connect(service.database) as connection:
        connection.executemany("INSERT INTO search_history(query,mode,used_at) VALUES(?,?,?)", [
            ("newest", "keyword", "2026-09-08T12:00:00+00:00"),
            ("newest", "semantic", "2026-09-08T01:10:30+00:00"),
            *[(f"older-{number:02}", "keyword", f"2026-09-08T01:{number:02}:00+00:00") for number in range(19)],
        ])
    history = service.facets()["history"]
    assert history[0] == "newest"
    assert len(history) == 20
    assert len(set(history)) == 20


def test_health_requests_counts_without_expanding_receipts(service, monkeypatch):
    selections = []
    original = service.history.status

    def observe(receipt_ids=None):
        selections.append(receipt_ids)
        return original(receipt_ids)

    monkeypatch.setattr(service.history, "status", observe)
    status = service.health()["searchHistory"]
    assert status["pending"] == 0 and "receipts" not in status
    assert selections == [[]]


def test_personal_restore_preserves_failed_and_pending_history(service, tmp_path, monkeypatch):
    backup = service.personal_backup.export(str(tmp_path / "backups"))
    with connect(service.database) as connection:
        connection.execute("CREATE TRIGGER reject_restore_history BEFORE INSERT ON user_search_history BEGIN SELECT RAISE(ABORT, 'retain failed'); END")
    failed = service.organization.record_search({"query": "failed-before-restore"})
    service.history.flush(timeout=3)
    assert service.history.receipt(failed["receiptId"])["state"] == "failed"
    monkeypatch.setattr(service.history, "_start_projector", lambda: None)
    pending = service.organization.record_search({"query": "pending-before-restore"})
    preview = service.personal_backup.preview(backup["path"], mode="replace")
    service.personal_backup.restore(preview["token"], confirmed=True)
    receipts = service.history.status()["receipts"]
    assert {item["receiptId"]: item["state"] for item in receipts} == {
        failed["receiptId"]: "failed", pending["receiptId"]: "pending",
    }
    with connect(service.database) as connection:
        connection.execute("DROP TRIGGER reject_restore_history")
    monkeypatch.undo()
    service.history.retry()
    service.history.flush(timeout=3)
    assert all(service.history.receipt(item["receiptId"])["state"] == "committed" for item in receipts)

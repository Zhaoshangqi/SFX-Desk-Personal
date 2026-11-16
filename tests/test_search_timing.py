import json
import time
import uuid

import pytest

from test_desktop_service import service
from test_desktop_store import fixture_store
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


def wait_for_record(root, predicate, timeout=3.0):
    path = root / "logs/search-performance.jsonl"
    deadline = time.monotonic() + timeout
    while True:
        try:
            payload = path.read_text(encoding="utf8")
        except FileNotFoundError:
            payload = ""
        for line in payload.splitlines(keepends=True):
            if not line.endswith("\n"):
                continue
            record = json.loads(line)
            if predicate(record):
                return record
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pytest.fail("Expected asynchronous search diagnostic did not arrive within timeout")
        time.sleep(min(.01, remaining))


def test_history_restore_separates_loading_from_identity_checks(service):
    first = service.search("door", mode="semantic")
    node = service.save_search_node(str(uuid.uuid4()), first["sessionId"])
    restored = service.search(tree_node_id=node["id"])
    phases = restored["performance"]["stagesMs"]
    assert {"history_restore", "identity_validation", "page"} <= phases.keys()
    assert restored["results"] == first["results"]


def test_search_reports_exclusive_backend_stages(service):
    result = service.search("door", mode="hybrid")
    timing = result["performance"]
    assert timing["version"] == 1
    assert timing["status"] == "ok"
    assert timing["totalMs"] >= 0
    assert {"scope", "keyword", "encoding", "vectors", "fusion", "snapshot", "page"} <= timing["stagesMs"].keys()
    assert sum(timing["stagesMs"].values()) == pytest.approx(timing["totalMs"], abs=.05)
    record = wait_for_record(service.data_root, lambda record: record.get("traceId") == timing["traceId"])
    assert record == timing
    assert "door" not in json.dumps(record)


def test_search_timing_does_not_break_readonly_log_directory(service, monkeypatch):
    from sfx_model_kit import search_timing

    def denied(*args, **kwargs):
        raise PermissionError("diagnostics unavailable")

    monkeypatch.setattr(search_timing, "write_record", denied)
    assert service.search("door", mode="hybrid")["results"]


def test_opt_in_details_separate_page_reads_from_history(service, monkeypatch):
    monkeypatch.setenv('SFX_SEARCH_DETAIL_TIMING', '1')
    result = service.search('door', mode='hybrid')
    timing = result['performance']
    assert {'page_identity', 'page_records', 'page_history', 'history_sqlite_write'} <= timing['detailsMs'].keys()
    assert all(value >= 0 for value in timing['detailsMs'].values())
    assert sum(timing['stagesMs'].values()) == pytest.approx(timing['totalMs'], abs=.05)
    assert 'door' not in json.dumps(timing)


def test_cancelled_search_is_logged_without_publishing_results(service):
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("door", mode="hybrid")
    record = wait_for_record(service.data_root, lambda record: record.get("status") == "cancelled")
    assert record["status"] == "cancelled"

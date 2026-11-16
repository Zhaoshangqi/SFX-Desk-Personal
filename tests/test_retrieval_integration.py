import hashlib
import inspect
import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import pytest

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.organization import search_options
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_history import SearchHistory
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_history import history_paths


LEGACY = json.loads((Path(__file__).parent / "fixtures/search-history-pre-policy.json").read_text(encoding="utf-8"))
ALL = {"version": 1, "mode": "all"}
AUTO = {"version": 1, "mode": "auto"}
MANUAL = {"version": 1, "mode": "manual", "threshold": .5}


def test_search_rpc_accepts_the_optional_policy_keyword():
    assert "retrieval_policy" in inspect.signature(DesktopService.search).parameters


def test_focused_snapshot_preserves_policy_on_restore(service):
    focused = {"version": 1, "mode": "focused"}
    original = service.search("door", mode="semantic", retrieval_policy=focused)
    node_id = str(uuid.uuid4())
    service.save_search_node(node_id, original["sessionId"])
    restored = service.search(tree_node_id=node_id)
    assert restored["results"] == original["results"]
    assert restored["retrieval"]["resultLimit"] == 2000
    assert restored["retrieval"]["requestedMode"] == "focused"


@pytest.mark.parametrize("fixture", LEGACY, ids=lambda fixture: fixture["name"])
def test_legacy_serialization_and_explicit_all_keep_frozen_signature(fixture):
    original = json.loads(fixture["optionsJson"])
    for options in (original, {**original, "retrievalPolicy": ALL}):
        encoded = json.dumps(search_options(options), ensure_ascii=False, sort_keys=True, allow_nan=False)
        assert encoded == fixture["optionsJson"]
        assert hashlib.sha256(encoded.encode("utf-8")).hexdigest() == fixture["signature"]


@pytest.mark.parametrize("state", ["pending", "failed", "committed"])
def test_frozen_pre_policy_journal_reopens_without_rewriting_events(history_paths, state):
    database, journal = history_paths
    SearchHistory(database, journal).close()
    receipts = [str(uuid.uuid4()) for fixture in LEGACY]
    timestamps = [f"2026-09-08T00:00:00.{number:06d}+00:00" for number in range(1, len(LEGACY) + 1)]
    with closing(sqlite3.connect(journal)) as connection:
        with connection:
            connection.execute("UPDATE metadata SET high_water=?", (timestamps[-1],))
            connection.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", [
                (receipt_id, fixture["optionsJson"], fixture["signature"], timestamp, state, "legacy failure" if state == "failed" else None)
                for receipt_id, fixture, timestamp in zip(receipts, LEGACY, timestamps)
            ])
    if state == "committed":
        with closing(sqlite3.connect(database)) as connection:
            with connection:
                for fixture, timestamp in zip(LEGACY, timestamps):
                    options = json.loads(fixture["optionsJson"])
                    connection.execute("INSERT INTO user_search_history VALUES(?,?,?)", (fixture["signature"], fixture["optionsJson"], timestamp))
                    if options["query"]:
                        connection.execute("INSERT INTO search_history VALUES(?,?,?)", (options["query"], options["mode"], timestamp))
    reopened = SearchHistory(database, journal)
    try:
        if state == "failed":
            assert reopened.status()["failed"] == len(LEGACY)
            reopened.retry()
        assert reopened.flush(timeout=10)["drained"]
        for receipt_id, fixture, timestamp in zip(receipts, LEGACY, timestamps):
            options = {**json.loads(fixture["optionsJson"]), "retrievalPolicy": ALL}
            result = reopened.enqueue(options, receipt_id)
            assert result["state"] == "committed" and result["usedAt"] == timestamp
        with closing(sqlite3.connect(journal)) as connection:
            retained = connection.execute("SELECT options_json,signature,used_at FROM events ORDER BY used_at").fetchall()
        assert retained == [(fixture["optionsJson"], fixture["signature"], timestamp) for fixture, timestamp in zip(LEGACY, timestamps)]
    finally:
        reopened.close(timeout=10)


def test_all_mode_preserves_complete_ordered_rows_and_snapshot_policy(service):
    baseline = service.search("door", mode="semantic", limit=1)
    explicit = service.search("door", mode="semantic", retrieval_policy=ALL, limit=1)
    assert service.search_sessions.get(baseline["sessionId"]).rows.tobytes() == service.search_sessions.get(explicit["sessionId"]).rows.tobytes()
    assert explicit["retrieval"]["requestedMode"] == "all"
    assert explicit["retrieval"]["candidateCount"] == explicit["total"] == 2
    page = service.search(session_id=explicit["sessionId"], offset=1, limit=1)
    assert page["retrieval"] == explicit["retrieval"]
    with pytest.raises(ValueError, match="分页"):
        service.search(session_id=explicit["sessionId"], retrieval_policy=ALL)


def test_manual_gate_preserves_survivor_rrf_and_raw_scores(service):
    baseline = service.search("door", mode="semantic")
    gated = service.search("door", mode="semantic", retrieval_policy=MANUAL)
    assert gated["results"] == baseline["results"][:1]
    assert gated["total"] == 1
    assert gated["retrieval"]["threshold"] == .5
    assert gated["retrieval"]["candidateCount"] == 2
    assert gated["retrieval"]["excludedCount"] == 1
    gated["retrieval"]["threshold"] = -1
    assert service.search(session_id=gated["sessionId"])["retrieval"]["threshold"] == .5
    service.history.flush(timeout=10)
    recent = service.organization.summary()["searchHistory"]
    assert recent[0]["options"]["retrievalPolicy"] == MANUAL


def test_hybrid_keeps_low_semantic_and_metadata_only_keyword_hits(service):
    baseline = service.search("wind", mode="hybrid")
    gated = service.search("wind", mode="hybrid", retrieval_policy=MANUAL)
    assert gated["results"] == baseline["results"]
    assert gated["retrieval"]["keywordRetainedBelowThreshold"] == 2
    assert {item["fileName"] for item in gated["results"]} == {"metal.wav", "wind.wav", "bad.wav"}


def test_gated_parent_stays_strict_for_all_child_and_zero_matches(service):
    parent = service.search("door", mode="semantic", retrieval_policy=MANUAL)
    child = service.search("wind", mode="semantic", retrieval_policy=ALL, within_session=parent["sessionId"])
    assert {item["id"] for item in child["results"]} == {parent["results"][0]["id"]}
    empty = service.search("wind", mode="semantic", retrieval_policy=MANUAL, filters={"extension": "mp3"})
    assert empty["total"] == 0 and empty["results"] == []
    assert empty["retrieval"]["acceptedCount"] == 0
    assert "historyReceipt" not in child


def test_zero_gate_does_not_pad_but_keyword_and_browse_bypass(service, monkeypatch):
    original = service._semantic

    def low_scores(connection, embedding, allowed, limit, *, strict_scores=False):
        return [(file_id, .1) for file_id, score in original(connection, embedding, allowed, limit, strict_scores=strict_scores)]

    monkeypatch.setattr(service, "_semantic", low_scores)
    empty = service.search("door", mode="semantic", retrieval_policy=AUTO)
    assert empty["total"] == 0 and empty["retrieval"]["applied"]
    keyword_baseline = service.search("door", mode="keyword")
    keyword = service.search("door", mode="keyword", retrieval_policy=MANUAL)
    assert keyword["results"] == keyword_baseline["results"]
    assert keyword["total"] == keyword_baseline["total"] and keyword["retrieval"]["reason"] == "keyword_only"
    browse = service.search(retrieval_policy=AUTO)
    assert browse["total"] == 3 and browse["retrieval"]["reason"] == "browse"


def test_policy_is_preserved_through_saved_backup_and_legacy_reset(service, tmp_path):
    service.organization.save_search("gated", {"query": "door", "mode": "semantic", "retrievalPolicy": MANUAL})
    service.organization.save_search("legacy", {"query": "wind"})
    backup = service.personal_backup.export(str(tmp_path / "policy-backups"))
    service.organization.save_search("gated", {"query": "changed"}, replace=True)
    preview = service.personal_backup.preview(backup["path"], mode="replace")
    service.personal_backup.restore(preview["token"], confirmed=True)
    saved = {item["name"]: item["options"] for item in service.organization.summary()["savedSearches"]}
    assert saved["gated"]["retrievalPolicy"] == MANUAL
    assert "retrievalPolicy" not in saved["legacy"]


def test_invalid_policy_and_cancelled_gate_do_not_publish_or_accept(service):
    before = list(service.search_sessions.snapshots)
    with pytest.raises(ValueError):
        service.search("door", mode="semantic", retrieval_policy={"version": 2, "mode": "auto"})
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("door", mode="semantic", retrieval_policy=AUTO)
    assert list(service.search_sessions.snapshots) == before
    assert service.history.status()["pending"] == service.history.status()["committed"] == 0


def test_semantic_failure_keeps_explicit_lexical_fallback(service, monkeypatch):
    def unavailable(text):
        raise RuntimeError("model unavailable for gate fixture")

    monkeypatch.setattr(service.runtime, "embed_text", unavailable)
    result = service.search("wind", mode="hybrid", retrieval_policy=AUTO)
    assert {item["fileName"] for item in result["results"]} == {"wind.wav", "bad.wav"}
    assert "model unavailable" in result["warning"]
    assert result["retrieval"]["reason"] == "semantic_unavailable"
    assert result["retrieval"]["applied"] is False


def test_refinement_uses_all_gated_members_not_the_visible_page(service, monkeypatch):
    with connect(service.database) as connection:
        seed = dict(connection.execute("SELECT * FROM audio_files ORDER BY id LIMIT 1").fetchone())
        columns = list(seed)
        records = [{**seed, "id": 1000 + number, "path": f"E:\\gate-fixture\\{number}.wav", "file_name": f"gate-{number}.wav"} for number in range(400)]
        connection.executemany("INSERT INTO audio_files(" + ",".join(columns) + ") VALUES(" + ",".join("?" for column in columns) + ")",
                               [tuple(record[column] for column in columns) for record in records])

    def population(connection, embedding, allowed, limit, *, strict_scores=False):
        return sorted([(file_id, (file_id - 1000) / 400) for file_id in allowed if file_id >= 1000], key=lambda item: (-item[1], item[0]))

    monkeypatch.setattr(service, "_semantic", population)
    parent = service.search("door", mode="semantic", retrieval_policy=MANUAL, limit=1)
    assert parent["total"] == 200 and len(parent["results"]) == 1
    child = service.search("wind", mode="semantic", retrieval_policy=ALL, within_session=parent["sessionId"], limit=1)
    assert child["scopeTotal"] == child["total"] == 200
    assert child["retrieval"]["candidateCount"] == 200
    assert set(service.search_sessions.get(child["sessionId"]).rows["id"]) == set(service.search_sessions.get(parent["sessionId"]).rows["id"])

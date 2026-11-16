import copy
import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

import sfx_model_kit.desktop_service as desktop_service
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, import_soundseeker
from sfx_model_kit.external_reference import AUDIO_MODEL_PATH
from sfx_model_kit.organization import search_options
from sfx_model_kit.personal_backup import validate_payload
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_history import SearchHistory
from test_desktop_service import FakeRuntime, service
from test_desktop_store import fixture_store
from test_search_history import history_paths


ALL = {"version": 1, "mode": "all"}
AUTO = {"version": 1, "mode": "auto"}
LEGACY = json.loads((Path(__file__).parent / "fixtures/search-history-pre-policy.json").read_text(encoding="utf-8"))


def manual(threshold):
    return {"version": 1, "mode": "manual", "threshold": threshold}


def query_component(service, monkeypatch, score):
    embedding = np.zeros((1, 512), dtype=np.float32)
    embedding[0, 0] = score
    monkeypatch.setattr(service.runtime, "embed_text", lambda query: embedding.copy())
    return float(embedding[0, 0])


def add_population(service, monkeypatch, scores):
    with connect(service.database) as connection:
        seed = dict(connection.execute("SELECT * FROM audio_files ORDER BY id LIMIT 1").fetchone())
        columns = list(seed)
        records = [
            {**seed, "id": 1000 + number, "path": f"E:\\retrieval-review-fixture\\{number}.wav", "file_name": f"review-{number}.wav"}
            for number in range(len(scores))
        ]
        connection.executemany(
            "INSERT INTO audio_files(" + ",".join(columns) + ") VALUES(" + ",".join("?" for column in columns) + ")",
            [tuple(record[column] for column in columns) for record in records],
        )
    population = dict(zip(range(1000, 1000 + len(scores)), scores))

    def semantic(connection, embedding, allowed, limit, *, strict_scores=False):
        assert limit == len(allowed)
        assert type(strict_scores) is bool
        return sorted(((file_id, score) for file_id, score in population.items() if file_id in allowed), key=lambda row: (-row[1], row[0]))

    monkeypatch.setattr(service, "_semantic", semantic)
    return population


@pytest.mark.parametrize("policy", [AUTO, manual(-1)], ids=["auto", "manual"])
@pytest.mark.parametrize("score", [float("nan"), float("-inf"), -1.00002, 1.00002, float("inf")], ids=["nan", "negative-infinity", "below-range", "above-range", "positive-infinity"])
def test_real_vector_path_rejects_invalid_scores_before_snapshot_or_history(service, monkeypatch, policy, score):
    query_component(service, monkeypatch, score)
    with np.errstate(invalid="ignore"), pytest.raises(ValueError, match="CLAP similarity"):
        service.search("door", mode="semantic", retrieval_policy=policy)
    assert not service.search_sessions.snapshots
    assert service.history.status()["pending"] == service.history.status()["committed"] == 0


@pytest.mark.parametrize("score", [-1.000000238, 1.000000238], ids=["negative-roundoff", "positive-roundoff"])
def test_real_vector_roundoff_preserves_unclipped_raw_output(service, monkeypatch, score):
    expected = query_component(service, monkeypatch, score)
    result = service.search("door", mode="semantic", retrieval_policy=manual(-1))
    row = next(item for item in result["results"] if item["fileName"] == "metal.wav")
    assert row["semanticScore"] == expected
    assert result["retrieval"]["semanticAcceptedCount"] == 2


@pytest.mark.parametrize("direction", [-1, 1], ids=["negative", "positive"])
def test_accepted_import_with_unit_query_still_rejects_out_of_range_similarity(fixture_store, tmp_path, monkeypatch, direction):
    database, source = fixture_store
    matrix = np.fromfile(source / "vectors.bin", dtype="<f4").reshape(2, 512)
    matrix[1, 0] = 1.00002
    matrix.tofile(source / "vectors.bin")
    imported = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert imported["vectors"] == 2
    instance = DesktopService(database.parent, tmp_path / "models")
    instance.runtime = FakeRuntime()
    try:
        query_component(instance, monkeypatch, direction)
        with pytest.raises(ValueError, match="CLAP similarity"):
            instance.search("door", mode="semantic", retrieval_policy=manual(-1))
        assert not instance.search_sessions.snapshots
    finally:
        instance.close()


@pytest.mark.parametrize("score", [float("nan"), -1.00002, 1.00002], ids=["nan", "below-range", "above-range"])
def test_explicit_all_keeps_legacy_vector_path_bytes_even_for_invalid_scores(service, monkeypatch, score):
    query_component(service, monkeypatch, score)
    with np.errstate(invalid="ignore"):
        baseline = service.search("door", mode="semantic")
        explicit = service.search("door", mode="semantic", retrieval_policy=ALL)
    assert service.search_sessions.get(baseline["sessionId"]).rows.tobytes() == service.search_sessions.get(explicit["sessionId"]).rows.tobytes()
    assert "distribution" not in explicit["retrieval"]


@pytest.mark.parametrize("personalization,sort", [("neutral", "relevance"), ("boost", "relevance"), ("demote", "relevance"), ("boost", "name"), ("neutral", "duration")])
def test_hybrid_real_fts_full_fusion_survives_gate_sort_and_personalization(service, monkeypatch, personalization, sort):
    add_population(service, monkeypatch, [.05])
    with connect(service.database) as connection:
        file_ids = {row["file_name"]: row["id"] for row in connection.execute("SELECT id,file_name FROM audio_files")}
        connection.execute("INSERT INTO favorites(file_id) VALUES(?)", (file_ids["wind.wav"],))
    candidates = [(file_ids["metal.wav"], .8), (file_ids["wind.wav"], .1), (1000, .05)]
    strict_calls = []

    def semantic(connection, embedding, allowed, limit, *, strict_scores=False):
        assert type(strict_scores) is bool
        strict_calls.append(strict_scores)
        return [row for row in candidates if row[0] in allowed]

    monkeypatch.setattr(service, "_semantic", semantic)
    baseline = service.search("wind", mode="hybrid", personalization_mode=personalization, sort=sort)
    gated = service.search("wind", mode="hybrid", retrieval_policy=manual(.5), personalization_mode=personalization, sort=sort)
    assert strict_calls == [False, True]
    assert gated["results"] == [row for row in baseline["results"] if row["id"] != 1000]
    original_rows = service.search_sessions.get(baseline["sessionId"]).rows
    assert service.search_sessions.get(gated["sessionId"]).rows.tobytes() == original_rows[original_rows["id"] != 1000].tobytes()
    assert {key: gated["retrieval"][key] for key in ("candidateCount", "acceptedCount", "excludedCount", "semanticCandidateCount", "keywordRetainedBelowThreshold")} == {
        "candidateCount": 4, "acceptedCount": 3, "excludedCount": 1, "semanticCandidateCount": 3, "keywordRetainedBelowThreshold": 2,
    }


def test_auto_statistics_use_full_strict_parent_and_empty_children_stay_empty(service, monkeypatch):
    add_population(service, monkeypatch, [.1] * 96 + [.4] * 16 + [.6] * 16)
    baseline = service.search("door", mode="semantic", retrieval_policy=AUTO, limit=1)
    assert baseline["total"] == 32
    assert baseline["retrieval"]["distribution"] == {"count": 128, "median": .1, "mad": 0}
    parent = service.search("door", mode="semantic", retrieval_policy=manual(.3), limit=1)
    child = service.search("door", mode="semantic", retrieval_policy=AUTO, within_session=parent["sessionId"])
    assert child["scopeTotal"] == child["retrieval"]["candidateCount"] == 32
    assert child["retrieval"]["threshold"] == pytest.approx(.5 + 3 * 1.4826 * .1)
    assert child["results"] == []
    empty = service.search("wind", mode="hybrid", retrieval_policy=ALL, within_session=child["sessionId"])
    assert empty["total"] == empty["scopeTotal"] == empty["retrieval"]["candidateCount"] == 0
    assert "historyReceipt" not in child and "historyReceipt" not in empty
    snapshot = service.search_sessions.get(parent["sessionId"])
    service.search_sessions.snapshots[snapshot.token] = replace(snapshot, expires_at=0)
    with pytest.raises(ValueError, match="未扩大搜索范围"):
        service.search("wind", retrieval_policy=ALL, within_session=snapshot.token)


@pytest.mark.parametrize("count,score,threshold,accepted", [(31, .4, .2, 31), (32, .4, .4, 32), (32, .199, .2, 0)])
def test_service_small_and_flat_populations_never_pad(service, monkeypatch, count, score, threshold, accepted):
    add_population(service, monkeypatch, [score] * count)
    result = service.search("door", mode="semantic", retrieval_policy=AUTO, limit=1)
    assert result["total"] == accepted
    assert result["retrieval"]["threshold"] == threshold
    assert result["retrieval"]["distribution"] == {"count": count, "median": score, "mad": 0}


def test_nested_page_diagnostics_are_frozen_and_pages_never_reexecute(service, monkeypatch):
    policy = copy.deepcopy(AUTO)
    first = service.search("door", mode="semantic", retrieval_policy=policy, limit=1)
    expected = copy.deepcopy(first["retrieval"])
    policy["mode"] = "all"
    first["retrieval"]["distribution"]["median"] = 99
    first["retrieval"]["acceptedCount"] = 99
    service.search("door", mode="semantic", retrieval_policy=manual(1))

    def forbidden(*args, strict_scores=False, **kwargs):
        pytest.fail("Snapshot paging must not recompute scores or write search history")

    monkeypatch.setattr(service, "_semantic", forbidden)
    monkeypatch.setattr(service, "models", forbidden)
    monkeypatch.setattr(service.organization, "record_search", forbidden)
    for offset in (0, 1, 0):
        page = service.search(session_id=first["sessionId"], offset=offset, limit=1)
        assert page["retrieval"] == expected
        page["retrieval"]["distribution"].clear()
    assert service.search_sessions.get(first["sessionId"]).metadata["retrieval"] == expected


@pytest.mark.parametrize("failure", ["error", "cancel-during-gate"])
def test_gate_failure_never_accepts_history_or_evicts_an_existing_snapshot(service, monkeypatch, failure):
    service.search_sessions.max_sessions = 1
    previous = service.search()
    snapshot = service.search_sessions.get(previous["sessionId"])
    expected_bytes = snapshot.rows.tobytes()
    expected_metadata = copy.deepcopy(snapshot.metadata)
    context = RequestContext()
    original_gate = desktop_service.apply_retrieval_policy
    called = []

    def interrupted_gate(ranked, keyword, semantic, policy, **kwargs):
        called.append(True)
        if failure == "error":
            semantic = [(file_id, float("nan")) for file_id, score in semantic]
        result = original_gate(ranked, keyword, semantic, policy, **kwargs)
        context.cancel()
        return result

    monkeypatch.setattr("sfx_model_kit.desktop_service.apply_retrieval_policy", interrupted_gate)
    with request_context(context):
        context.start()
        with pytest.raises(ValueError if failure == "error" else RequestCancelled):
            service.search("door", mode="semantic", retrieval_policy=AUTO)
    assert called == [True] and not context.committed
    assert list(service.search_sessions.snapshots) == [snapshot.token]
    assert service.search_sessions.get(snapshot.token).rows.tobytes() == expected_bytes
    assert service.search_sessions.get(snapshot.token).metadata == expected_metadata
    status = service.history.status()
    assert status["pending"] == status["failed"] == status["committed"] == 0
    assert service.history.recent() == []


@pytest.mark.parametrize("failure", ["exception", "empty"])
def test_fallback_keeps_lexical_membership_and_strict_scope(service, monkeypatch, failure):
    parent = service.search("door", mode="semantic", retrieval_policy=manual(.5))

    def unavailable(connection, embedding, allowed, limit, *, strict_scores=False):
        assert strict_scores is True
        if failure == "exception":
            raise RuntimeError("review semantic unavailable")
        return []

    monkeypatch.setattr(service, "_semantic", unavailable)
    lexical = service.search("wind", mode="keyword", within_session=parent["sessionId"])
    fallback = service.search("wind", mode="hybrid", retrieval_policy=AUTO, within_session=parent["sessionId"])
    assert fallback["results"] == lexical["results"] == []
    assert fallback["retrieval"]["reason"] == ("semantic_unavailable" if failure == "exception" else "no_semantic_candidates")
    assert fallback["retrieval"]["threshold"] is None and not fallback["retrieval"]["applied"]
    assert fallback["warning"]


@pytest.mark.parametrize("state", ["pending", "failed", "committed"])
def test_mixed_legacy_and_new_policy_journal_is_canonical_and_retry_compatible(history_paths, state):
    database, journal = history_paths
    SearchHistory(database, journal).close()
    fixtures = copy.deepcopy(LEGACY)
    for policy in (AUTO, manual(-0.0), manual(1)):
        encoded = json.dumps(search_options({"query": "door", "retrievalPolicy": policy}), ensure_ascii=False, sort_keys=True, allow_nan=False)
        fixtures.append({"optionsJson": encoded, "signature": hashlib.sha256(encoded.encode("utf-8")).hexdigest()})
    events = [
        (str(uuid.uuid4()), fixture["optionsJson"], fixture["signature"], f"2026-09-08T00:00:00.{number:06d}+00:00", state, "review failure" if state == "failed" else None)
        for number, fixture in enumerate(fixtures, 1)
    ]
    with closing(sqlite3.connect(journal)) as connection, connection:
        connection.execute("UPDATE metadata SET high_water=?", (events[-1][3],))
        connection.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", events)
    if state == "committed":
        with connect(database) as connection:
            for receipt_id, encoded, signature, timestamp, event_state, error in events:
                options = json.loads(encoded)
                connection.execute("INSERT INTO user_search_history VALUES(?,?,?)", (signature, encoded, timestamp))
                if options["query"]:
                    connection.execute("INSERT OR REPLACE INTO search_history VALUES(?,?,?)", (options["query"], options["mode"], timestamp))
    reopened = SearchHistory(database, journal)
    try:
        if state == "failed":
            reopened.retry()
        assert reopened.flush(timeout=10)["drained"]
        for receipt_id, encoded, signature, timestamp, event_state, error in events:
            options = json.loads(encoded)
            options.setdefault("retrievalPolicy", ALL)
            receipt = reopened.enqueue(options, receipt_id)
            assert receipt["state"] == "committed" and receipt["usedAt"] == timestamp
        with closing(sqlite3.connect(journal)) as connection:
            retained = connection.execute("SELECT options_json,signature,used_at FROM events ORDER BY used_at").fetchall()
        assert retained == [event[1:4] for event in events]
    finally:
        reopened.close(timeout=10)


@pytest.mark.parametrize("restore_mode", ["merge", "replace"])
def test_backup_roundtrip_keeps_auto_manual_and_reference_options(service, tmp_path, restore_mode):
    reference = service.search(mode="keyword")["results"][0]["id"]
    external = json.loads(next(fixture["optionsJson"] for fixture in LEGACY if fixture["name"] == "external_reference"))
    options_by_name = {
        "legacy": {"query": "wind", "retrievalPolicy": ALL},
        "auto": {"query": "door", "retrievalPolicy": AUTO},
        "negative": {"query": "door", "retrievalPolicy": manual(-.5)},
        "internal": {"mode": "audio", "referenceId": reference, "retrievalPolicy": manual(-0.0)},
        "external": {**external, "retrievalPolicy": manual(1)},
    }
    for name, options in options_by_name.items():
        service.organization.save_search(name, options)
    backup = service.personal_backup.export(str(tmp_path / "review-backups"))
    for name in options_by_name:
        service.organization.delete_search(name)
    preview = service.personal_backup.preview(backup["path"], mode=restore_mode)
    service.personal_backup.restore(preview["token"], confirmed=True)
    restored = {row["name"]: row["options"] for row in service.organization.summary()["savedSearches"]}
    assert restored == {name: search_options(options) for name, options in options_by_name.items()}


@pytest.mark.parametrize("policy", [AUTO, manual(.5)], ids=["auto", "manual"])
def test_external_reference_without_query_is_gated_without_audio_or_model_reads(service, monkeypatch, policy):
    external = json.loads(next(fixture["optionsJson"] for fixture in LEGACY if fixture["name"] == "external_reference"))["externalReference"]
    service.model_hashes = {AUDIO_MODEL_PATH: external["modelSha256"]}

    def forbidden(*args, **kwargs):
        pytest.fail("Prepared external reference must not load a model or source audio")

    monkeypatch.setattr(service, "file_path", forbidden)
    monkeypatch.setattr(service, "models", forbidden)
    baseline = service.search(mode="audio", external_reference=external)
    gated = service.search(mode="audio", external_reference=external, retrieval_policy=policy)
    assert gated["retrieval"]["applied"] and gated["retrieval"]["candidateCount"] == 2
    assert gated["results"] == baseline["results"][:1]
    assert service.history.flush(timeout=10)["drained"]
    assert service.organization.summary()["searchHistory"][0]["options"]["retrievalPolicy"] == policy


@pytest.mark.parametrize("policy", [manual(True), manual(".5"), manual(float("nan")), {**AUTO, "threshold": .5}])
def test_backup_validation_rejects_malformed_policy_without_touching_saved_queries(service, policy):
    service.organization.save_search("review", {"query": "door", "retrievalPolicy": AUTO})
    with connect(service.database) as connection:
        payload = service.personal_backup.snapshot(connection)
    original = copy.deepcopy(payload)
    options = json.loads(payload["saved_searches"][0]["options_json"])
    options["retrievalPolicy"] = policy
    payload["saved_searches"][0]["options_json"] = json.dumps(options)
    with pytest.raises(ValueError):
        validate_payload(payload)
    with connect(service.database) as connection:
        assert service.personal_backup.snapshot(connection) == original

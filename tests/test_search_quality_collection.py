import copy
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from collect_search_quality import IsolationGuard, finalize_checks, load_corpus, page_evidence, result_evidence, source_hashes, summarize_timings, verify_gate_subset, worksheet_rows, write_artifacts


CORPUS = Path(__file__).resolve().parents[1] / "scripts/search_quality_corpus.json"


def test_fixed_corpus_preserves_required_families():
    corpus = load_corpus(CORPUS)
    cases = corpus["cases"]
    assert len({case["id"] for case in cases}) == len(cases)
    assert sum(case["family"] == "english-semantic" for case in cases) == 20
    assert sum(case["family"] == "chinese-hybrid" for case in cases) == 20
    assert {"boolean-keyword", "phrase-keyword", "natural-negation", "onomatopoeia", "indexed-reference"} <= {case["family"] for case in cases}
    assert {case["referenceSlot"] for case in cases if "referenceSlot" in case} == {0, 1, 2}


@pytest.mark.parametrize("mutation", ["duplicate", "empty", "unknown-field", "wrong-mode", "bad-reference", "missing-family"])
def test_corpus_rejects_invalid_contract(tmp_path, mutation):
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    if mutation == "duplicate":
        corpus["cases"].append(copy.deepcopy(corpus["cases"][0]))
    elif mutation == "empty":
        corpus["cases"][0]["query"] = ""
    elif mutation == "unknown-field":
        corpus["cases"][0]["expectedScore"] = 1
    elif mutation == "wrong-mode":
        corpus["cases"][0]["mode"] = "precise"
    elif mutation == "bad-reference":
        next(case for case in corpus["cases"] if "referenceSlot" in case)["referenceSlot"] = True
    else:
        corpus["cases"] = [case for case in corpus["cases"] if case["family"] != "natural-negation"]
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus), encoding="utf-8")
    with pytest.raises(ValueError):
        load_corpus(path)


def fixture_response(count=61):
    rows = np.zeros(count, dtype=[("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])
    rows["id"] = np.arange(1, count + 1)
    rows["score"] = np.arange(count, 0, -1) / 100
    rows["keyword"] = np.nan
    rows["semantic"] = 0.2
    snapshot = SimpleNamespace(rows=rows)
    service = SimpleNamespace(search_sessions=SimpleNamespace(get=lambda token: snapshot))
    response = {"sessionId": "snapshot", "total": count, "totalIsExact": True, "hasMore": count > 50,
                "results": [{"id": index + 1, "fileName": "=untrusted.wav", "path": "@path", "score": float(rows[index]["score"]),
                             "keywordScore": None, "semanticScore": 0.2} for index in range(min(count, 50))],
                "query": "sound", "mode": "semantic", "sort": "relevance", "warning": None,
                "translatedQuery": None, "retrieval": {"requestedMode": "all"}, "withinResults": False, "scopeTotal": None}
    return service, response, rows


def test_evidence_hashes_off_page_scores_and_order_and_keeps_raw_scores():
    service, response, rows = fixture_response()
    original = result_evidence(service, response)
    rows["semantic"][-1] = 0.5
    changed = result_evidence(service, response)
    assert original["fullRankingSha256"] != changed["fullRankingSha256"]
    assert original["orderedIdsSha256"] == changed["orderedIdsSha256"]
    rows["id"][-2:] = rows["id"][-2:][::-1]
    assert changed["orderedIdsSha256"] != result_evidence(service, response)["orderedIdsSha256"]
    assert original["top50"][0]["keywordScore"] is None
    assert original["top50"][0]["semanticScore"] == 0.2
    assert original["humanRelevance"] == "not_scored"


@pytest.mark.parametrize("mutation", ["wrong-total", "inexact", "wrong-page", "duplicate-id", "nonfinite-rank", "score-mismatch"])
def test_evidence_rejects_inconsistent_snapshot(mutation):
    service, response, rows = fixture_response()
    if mutation == "wrong-total":
        response["total"] += 1
    elif mutation == "inexact":
        response["totalIsExact"] = False
    elif mutation == "wrong-page":
        response["results"][0]["id"] = 10000
    elif mutation == "duplicate-id":
        rows["id"][-1] = rows["id"][-2]
    elif mutation == "nonfinite-rank":
        rows["score"][-1] = np.nan
    else:
        response["results"][0]["semanticScore"] = 0.7
    with pytest.raises(ValueError):
        result_evidence(service, response)


def test_worksheet_is_unscored_and_escapes_formula_text():
    service, response, _ = fixture_response()
    rows = worksheet_rows({"id": "query-01", "query": "-door", "family": "boolean-keyword", "review": "=manual"}, result_evidence(service, response))
    assert len(rows) == 50
    assert all(row["relevance_0_3"] == "" and row["notes"] == "" for row in rows)
    assert rows[0]["query"] == "'-door"
    assert rows[0]["fileName"] == "'=untrusted.wav"
    assert rows[0]["path"] == "'@path"
    assert rows[0]["review"] == "'=manual"


def test_guard_allows_only_exact_owned_databases_and_scratch_writes(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    database = root / "app.sqlite3"
    guard = IsolationGuard(root, {database, root / "search-history.sqlite3"})
    guard("sqlite3.connect", (str(database),))
    guard("sqlite3.connect", (database.as_uri() + "?mode=ro",))
    guard("sqlite3.connect", (":memory:",))
    guard("open", (str(root / "report.json"), "w", os.O_WRONLY))
    guard("open", (str(tmp_path / "model.onnx"), "r", os.O_RDONLY))
    guard("os.rename", (str(root / "part"), str(root / "final"), -1, -1))
    for target in (tmp_path / "outside.sqlite3", root / "other.sqlite3"):
        with pytest.raises(PermissionError):
            guard("sqlite3.connect", (str(target),))


@pytest.mark.parametrize("event", ["subprocess.Popen", "os.system", "socket.connect", "socket.bind", "os.startfile"])
def test_guard_forbids_process_network_and_desktop(tmp_path, event):
    with pytest.raises(PermissionError):
        IsolationGuard(tmp_path, set())(event, ("anything",))


@pytest.mark.parametrize("event,args", [("open", ("outside", "w", os.O_WRONLY)), ("os.remove", ("outside", -1)),
                                       ("os.mkdir", ("outside", 511, -1)), ("os.rename", ("inside", "outside", -1, -1)),
                                       ("os.link", ("outside", "inside", -1, -1)), ("os.symlink", ("outside", "inside", -1))])
def test_guard_rejects_outside_writes_and_links(tmp_path, event, args):
    root = tmp_path / "scratch"
    root.mkdir()
    paths = tuple(str(root / "ok") if value == "inside" else str(tmp_path / "outside") if value == "outside" else value for value in args)
    with pytest.raises(PermissionError):
        IsolationGuard(root, set())(event, paths)


def test_guard_rejects_existing_hardlinked_destination(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    outside = tmp_path / "original"
    outside.write_bytes(b"do not overwrite")
    linked = root / "linked"
    os.link(outside, linked)
    with pytest.raises(PermissionError):
        IsolationGuard(root, set())("open", (str(linked), "w", os.O_WRONLY))
    assert outside.read_bytes() == b"do not overwrite"


def test_owned_connect_rejects_attach_and_requires_explicit_uri(tmp_path):
    database = tmp_path / "app.sqlite3"
    guard = IsolationGuard(tmp_path, {database})
    with guard.connect(sqlite3.connect, database) as connection:
        connection.execute("CREATE TABLE proof(value)")
        with pytest.raises(sqlite3.DatabaseError):
            connection.execute("ATTACH DATABASE ':memory:' AS other")
    with pytest.raises(PermissionError):
        guard.connect(sqlite3.connect, database.as_uri() + "?mode=ro")
    with guard.connect(sqlite3.connect, database.as_uri() + "?mode=ro", uri=True) as connection:
        assert connection.execute("SELECT count(*) FROM proof").fetchone()[0] == 0


@pytest.mark.parametrize("mutation", ["english-mode", "chinese-mode", "boolean-version"])
def test_corpus_enforces_language_mode_and_policy_version(tmp_path, mutation):
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    if mutation == "boolean-version":
        next(case for case in corpus["cases"] if "retrievalPolicy" in case)["retrievalPolicy"]["version"] = True
    else:
        family = "english-semantic" if mutation == "english-mode" else "chinese-hybrid"
        next(case for case in corpus["cases"] if case["family"] == family)["mode"] = "keyword"
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus), encoding="utf-8")
    with pytest.raises(ValueError):
        load_corpus(path)


def test_source_identity_includes_runtime_schema():
    hashes = source_hashes()
    assert "src/sfx_model_kit/desktop_schema.sql" in hashes
    assert "scripts/collect_search_quality.py" in hashes


def test_timings_separate_first_family_call_from_shared_cache_followups():
    cases = [{"id": f"case-{index}", "family": "english-semantic", "queryMs": value} for index, value in enumerate([4000, 700, 800])]
    summary = summarize_timings(cases)["english-semantic"]
    assert summary["firstCaseId"] == "case-0" and summary["firstQueryMs"] == 4000
    assert summary["subsequentSamples"] == 2
    assert summary["subsequentMedianMs"] == 750
    assert "shared" in summary["scope"] and "OS" in summary["scope"]


@pytest.mark.parametrize("mutation", ["missing-negation", "missing-gate-policy", "changed-boolean"])
def test_corpus_is_fixed_not_just_family_counts(tmp_path, mutation):
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    if mutation == "missing-negation":
        corpus["cases"] = [case for case in corpus["cases"] if case["id"] != "bool-not"]
    elif mutation == "missing-gate-policy":
        del next(case for case in corpus["cases"] if case["id"] == "gate-auto")["retrievalPolicy"]
    else:
        next(case for case in corpus["cases"] if case["id"] == "bool-not")["query"] = "metal AND door"
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus), encoding="utf-8")
    with pytest.raises(ValueError):
        load_corpus(path)


def test_second_page_keeps_actual_scores_and_rejects_mismatch():
    service, first, rows = fixture_response()
    page = dict(first, hasMore=False, results=[dict(first["results"][0], id=int(row["id"]), score=float(row["score"])) for row in rows[50:100]])
    evidence = page_evidence(service, page, offset=50, token=first["sessionId"])
    assert len(evidence["rows"]) == 11 and evidence["rows"][0]["semanticScore"] == 0.2
    page["results"][0]["semanticScore"] = 0.8
    with pytest.raises(ValueError):
        page_evidence(service, page, offset=50, token=first["sessionId"])


def test_gate_control_checks_complete_membership_order_and_component_scores():
    _, _, control = fixture_response()
    control["semantic"] = 0.1
    control["semantic"][[0, 55, 60]] = 0.3
    control["keyword"][56] = 0.8
    selected = control[[0, 55, 56, 60]].copy()
    proof = verify_gate_subset(control, selected, {"applied": True, "threshold": 0.2}, "hybrid")
    assert proof["fullMembershipAndScoresExact"] is True and proof["controlTotal"] == 61
    with pytest.raises(ValueError):
        verify_gate_subset(control, selected[:-1], {"applied": True, "threshold": 0.2}, "hybrid")
    selected["keyword"][-1] = 100
    with pytest.raises(ValueError):
        verify_gate_subset(control, selected, {"applied": True, "threshold": 0.2}, "hybrid")


def test_postflight_error_is_recorded_and_prevents_complete():
    report = {"collectionComplete": True}
    def fail():
        raise OSError("owned input changed")
    finalize_checks(report, {"sourceMatch": lambda: True, "inputMatch": fail})
    assert report["sourceMatch"] is True and report["inputMatch"] is False
    assert report["collectionComplete"] is False and report["postflightErrors"][0]["check"] == "inputMatch"


def test_csv_failure_cannot_leave_a_success_report(tmp_path, monkeypatch):
    import collect_search_quality as collector
    service, response, _ = fixture_response()
    case = {"id": "fixture", "query": "sound", "family": "english-semantic", "review": "listen"}
    report = {"collectionComplete": True, "cases": [{"id": "fixture", "evidence": result_evidence(service, response)}]}
    def fail(*args, **kwargs):
        raise OSError("worksheet write failed")
    monkeypatch.setattr(collector.csv, "DictWriter", fail)
    path = write_artifacts(tmp_path, report, {"cases": [case]})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["collectionComplete"] is False and saved["artifactError"]["message"] == "worksheet write failed"

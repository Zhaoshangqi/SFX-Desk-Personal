import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np

from benchmark_search import PROJECT, QA_DATA
from sfx_model_kit.desktop_service import DesktopService


def verify_policy(service, params, baseline, policy):
    started = time.perf_counter()
    result = service.search(**params, retrieval_policy=policy, limit=50)
    elapsed = (time.perf_counter() - started) * 1000
    snapshot = service.search_sessions.get(result["sessionId"])
    raw = baseline.rows
    scores = np.clip(raw["semantic"], -1, 1)
    if policy["mode"] == "auto":
        center = float(np.median(scores))
        deviation = float(np.median(np.abs(scores - center)))
        threshold = min(1.0, max(.2, center + 3 * 1.4826 * deviation)) if len(scores) >= 32 else .2
    else:
        threshold = policy["threshold"]
    lexical = np.isfinite(raw["keyword"])
    keep = (scores >= threshold) | lexical if params["mode"] == "hybrid" else scores >= threshold
    expected = raw[keep]
    assert snapshot.rows.tobytes() == expected.tobytes(), (params, policy, "membership/order/scores changed")
    assert abs(result["retrieval"]["threshold"] - threshold) < 1e-12
    assert result["retrieval"]["candidateCount"] == len(raw)
    assert result["retrieval"]["acceptedCount"] == len(expected) == result["total"]
    page = service.search(session_id=result["sessionId"], offset=50, limit=50)
    assert page["retrieval"] == result["retrieval"]
    service.history.flush(timeout=10)
    return {"policy": policy, "threshold": threshold, "candidateCount": len(raw), "acceptedCount": len(expected),
            "orderedSubsetExact": True, "diagnosticsStableAcrossPages": True, "wallMs": elapsed}


def main():
    baseline_report = json.loads((PROJECT / "reports/relevance-distribution-2026-09-08.json").read_text(encoding="utf-8"))
    data = PROJECT / ".cache" / ("retrieval-catalog-" + uuid.uuid4().hex)
    data.mkdir()
    database = data / "app.sqlite3"
    with closing(sqlite3.connect((QA_DATA / "app.sqlite3").as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(database)) as destination:
            source.backup(destination)
            matrices = [Path(row[0]).resolve() for row in destination.execute("SELECT matrix_path FROM vector_generations WHERE state='active'")]
    owned_vectors = (PROJECT / "portable/SFX Desk Personal/data").resolve()
    if any(not path.is_relative_to(owned_vectors) and not path.is_relative_to(QA_DATA) for path in matrices):
        raise ValueError("Only own existing personal QA vectors are permitted")
    before = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}
    service = DesktopService(data, PROJECT / "models")
    checks = []
    try:
        for sample in baseline_report["samples"]:
            params = {"query": sample["query"], "mode": "semantic"}
            started = time.perf_counter()
            result = service.search(**params, retrieval_policy={"version": 1, "mode": "all"}, limit=50)
            elapsed = (time.perf_counter() - started) * 1000
            assert not result["warning"], result["warning"]
            snapshot = service.search_sessions.get(result["sessionId"])
            assert hashlib.sha256(snapshot.rows.tobytes()).hexdigest() == sample["orderedRowsSha256"], params
            policies = [verify_policy(service, params, snapshot, policy) for policy in (
                {"version": 1, "mode": "auto"}, {"version": 1, "mode": "manual", "threshold": .4})]
            checks.append({"params": params, "legacyOrderedFingerprintMatched": True, "allWallMs": elapsed, "policies": policies})
        for reference in baseline_report["references"]:
            params = {"mode": "audio", "reference_id": reference["referenceId"]}
            result = service.search(**params, limit=50)
            assert not result["warning"], result["warning"]
            snapshot = service.search_sessions.get(result["sessionId"])
            assert reference["referenceId"] not in snapshot.rows["id"]
            checks.append({"params": params, "policies": [verify_policy(service, params, snapshot, {"version": 1, "mode": "auto"})]})
        for query in ("metal door", "wind", "water", "玻璃", "雨水"):
            params = {"query": query, "mode": "hybrid"}
            result = service.search(**params, limit=50)
            assert not result["warning"], result["warning"]
            snapshot = service.search_sessions.get(result["sessionId"])
            checks.append({"params": params, "policies": [verify_policy(service, params, snapshot, {"version": 1, "mode": "manual", "threshold": .4})]})
        report = {"dataRoot": str(data), "checks": checks,
                  "vectorsUnchanged": before == {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices},
                  "desktopControlled": False, "sourceAudioRead": False, "humanRelevanceLabels": False,
                  "timingInterpretation": "Not an equivalent-work performance comparison: initial all query includes cold startup and text encoding; later policy calls may reuse text embeddings and retain different membership."}
        assert report["vectorsUnchanged"]
        path = PROJECT / "reports/retrieval-catalog-strict-2026-09-08.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(str(path), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

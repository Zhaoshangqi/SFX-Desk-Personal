import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np

from benchmark_search import PROJECT, QA_DATA, QUERIES
from sfx_model_kit.desktop_service import DesktopService


def main():
    data = PROJECT / ".cache" / ("relevance-profile-" + uuid.uuid4().hex)
    data.mkdir()
    database = data / "app.sqlite3"
    with closing(sqlite3.connect((QA_DATA / "app.sqlite3").as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(database)) as destination:
            source.backup(destination)
            matrices = [Path(row[0]).resolve() for row in destination.execute("SELECT matrix_path FROM vector_generations WHERE state='active'")]
    owned_vectors = (PROJECT / "portable/SFX Desk Personal/data").resolve()
    if any(not path.is_relative_to(owned_vectors) and not path.is_relative_to(QA_DATA) for path in matrices):
        raise ValueError("Only existing personal QA vector generations may be read")
    before = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}
    queries = [terms[1] for terms in QUERIES] + ["sound", "quiet silence", "quarterly tax invoice spreadsheet", "purple geometry algorithm"]
    samples = []
    service = DesktopService(data, PROJECT / "models")
    try:
        for query in queries:
            result = service.search(query, mode="semantic", limit=5)
            if result["warning"]:
                raise RuntimeError(result["warning"])
            snapshot = service.search_sessions.get(result["sessionId"])
            scores = snapshot.rows["semantic"]
            if not len(scores) or not np.all(np.isfinite(scores)):
                raise ValueError("Profile requires complete finite semantic scores")
            median = float(np.median(scores))
            deviation = float(np.median(np.abs(scores - median)))
            thresholds = {"medianPlus3RobustSigma": median + 3 * 1.4826 * deviation,
                          "medianPlus2RobustSigma": median + 2 * 1.4826 * deviation,
                          "floor018": 0.18, "floor020": 0.2, "floor025": 0.25}
            samples.append({"query": query, "count": len(scores), "quantiles": np.quantile(scores, [0, .25, .5, .75, .9, .95, .99, 1]).tolist(),
                            "medianAbsoluteDeviation": deviation, "thresholdCandidates": {name: {"score": threshold, "count": int(np.count_nonzero(scores >= threshold))} for name, threshold in thresholds.items()},
                            "orderedRowsSha256": hashlib.sha256(snapshot.rows.tobytes()).hexdigest(),
                            "top5": [{key: item[key] for key in ("id", "fileName", "semanticScore")} for item in result["results"]]})
        references = []
        for sample in samples[:5]:
            reference_id = sample["top5"][0]["id"]
            result = service.search(mode="audio", reference_id=reference_id, limit=5)
            if result["warning"]:
                raise RuntimeError(result["warning"])
            scores = service.search_sessions.get(result["sessionId"]).rows["semantic"]
            median = float(np.median(scores))
            deviation = float(np.median(np.abs(scores - median)))
            threshold = min(1.0, max(.2, median + 3 * 1.4826 * deviation))
            references.append({"referenceId": reference_id, "count": len(scores), "threshold": threshold,
                               "acceptedCount": int(np.count_nonzero(scores >= threshold)),
                               "quantiles": np.quantile(scores, [0, .25, .5, .75, .9, .95, .99, 1]).tolist()})
        report = {"dataRoot": str(data), "samples": samples, "references": references, "vectorsUnchanged": before == {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices},
                  "desktopControlled": False, "sourceAudioRead": False, "humanRelevanceLabels": False}
        if not report["vectorsUnchanged"]:
            raise RuntimeError("Personal vector metadata changed during profiling")
        path = PROJECT / "reports/relevance-distribution-2026-09-08.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(str(path), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

import argparse
import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np

from verify_packaged_history import JsonlWorker, require
from benchmark_result_pages import verify_complete_result_pages


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Balanced paired queries against two owned hidden Workers")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    arguments = parser.parse_args()
    catalog = arguments.catalog.resolve()
    require(catalog.is_relative_to(root / ".cache") and catalog.name == "app.sqlite3", "Use an owned QA catalog")
    packages = {"baseline": arguments.baseline.resolve(), "candidate": arguments.candidate.resolve()}
    require(all(path.is_relative_to(root / "portable-candidates") for path in packages.values()), "Use owned side-by-side packages")
    directory = root / ".cache" / ("identity-paired-" + uuid.uuid4().hex)
    directory.mkdir()
    models = directory / "empty-models"
    models.mkdir()
    workers = {}
    report = {"version": 2, "passed": False, "qaRoot": str(directory), "sourceCatalog": str(catalog),
              "design": "Two live owned Workers; serial ABBA-balanced query order; one first request plus 20 measurements per query and Worker",
              "limits": "First request is after health, not an OS disk-cold or model-cold measurement. Complete pages are verified outside timings and warm catalog pages before repeated measurements. No model inference, scanning, source-audio decoding, GUI, original-app comparison or human relevance claim. Host load remains uncontrolled. Complete ranking equality is checked between these two packages, not against an independent original-product oracle.",
              "completeProofScope": "Initial snapshot per query and Worker only; repeated samples compare first50 rows, total and stable diagnostics, not every repeated tail.",
              "runs": {}, "requestOrder": []}
    expected = {}
    try:
        for label, portable in packages.items():
            data = directory / label
            data.mkdir()
            with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(data / "app.sqlite3")) as destination:
                    source.backup(destination)
                    count = destination.execute("SELECT count(*) FROM audio_files").fetchone()[0]
            executable = portable / "resources/worker/sfx-worker.exe"
            environment = dict(os.environ, PYTHONPATH="", PYTHONHOME="", TEMP=str(directory), TMP=str(directory),
                               SFX_MODEL_ROOT=str(models), SFX_FFMPEG=str(models / "missing.exe"),
                               OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
            worker = JsonlWorker([str(executable), "--data", str(data), "--models", str(models)], directory, environment, label)
            workers[label] = worker
            worker.request("health", timeout=60)
            report["runs"][label] = {"files": count, "workerSha256": hashlib.sha256(executable.read_bytes()).hexdigest(), "queries": {}}
        for query, sort in [("", "relevance"), ("", "duration"), ("metal", "relevance"), ("door", "relevance"), ("wind", "relevance"), ("boom", "relevance")]:
            key = query or ("<browse-duration>" if sort == "duration" else "<browse>")
            params = {"query": query, "mode": "keyword", "limit": 50, "sort": sort}
            first_responses = {}
            for label, worker in workers.items():
                started = time.perf_counter()
                first = worker.request("search", params, timeout=60)
                elapsed = (time.perf_counter() - started) * 1000
                first_responses[label] = first
                observed = {"total": first["total"], "rows": first["results"],
                            "diagnostics": {field: first.get(field) for field in ("warning", "query", "mode", "sort", "translatedQuery", "retrieval", "withinResults", "scopeTotal")}}
                if key in expected:
                    require(observed == expected[key], f"First results differ for {key}")
                else:
                    expected[key] = observed
                report["runs"][label]["queries"][key] = {
                    "total": first["total"], "firstRequestWallMs": elapsed, "firstRequestServiceMs": first["elapsedMs"],
                    "samples": 20, "wallMs": [], "serviceMs": [],
                    "firstPageSha256": hashlib.sha256(json.dumps(observed, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
            proofs = {label: verify_complete_result_pages(worker, first_responses[label]) for label, worker in workers.items()}
            require(proofs["baseline"] == proofs["candidate"], f"Complete ordered results differ for {key}")
            for label, proof in proofs.items():
                report["runs"][label]["queries"][key]["completeResultProof"] = proof
            for iteration in range(20):
                order = ["baseline", "candidate"] if iteration % 2 == 0 else ["candidate", "baseline"]
                report["requestOrder"].append({"query": key, "iteration": iteration, "order": order})
                for label in order:
                    started = time.perf_counter()
                    response = workers[label].request("search", params, timeout=60)
                    elapsed = (time.perf_counter() - started) * 1000
                    observed = {"total": response["total"], "rows": response["results"],
                                "diagnostics": {field: response.get(field) for field in ("warning", "query", "mode", "sort", "translatedQuery", "retrieval", "withinResults", "scopeTotal")}}
                    require(observed == expected[key], f"Unstable {label}/{key}/{iteration}")
                    sample = report["runs"][label]["queries"][key]
                    sample["wallMs"].append(elapsed)
                    sample["serviceMs"].append(response["elapsedMs"])
            for label in workers:
                sample = report["runs"][label]["queries"][key]
                sample["wallMedianMs"] = float(np.median(sample["wallMs"]))
                sample["wallP95Ms"] = float(np.percentile(sample["wallMs"], 95))
                sample["serviceMedianMs"] = float(np.median(sample["serviceMs"]))
                sample["serviceP95Ms"] = float(np.percentile(sample["serviceMs"], 95))
            print(json.dumps({"query": key, "baselineMedianMs": report["runs"]["baseline"]["queries"][key]["wallMedianMs"],
                              "candidateMedianMs": report["runs"]["candidate"]["queries"][key]["wallMedianMs"]}), flush=True)
        for worker in workers.values():
            worker.eof()
            worker.cleanup()
        report["firstPagesAndCompleteCountsEqual"] = True
        report["initialCompleteOrderedRowsEqual"] = True
        report["passed"] = True
    finally:
        for worker in workers.values():
            worker.cleanup()
        report["processes"] = [worker.record for worker in workers.values()]
        report["passed"] = report["passed"] and len(workers) == 2 and all(
            worker.record["exited"] and worker.record["readerStopped"] and worker.record["exitCode"] == 0 for worker in workers.values())
        report_path = directory / "report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(report_path, flush=True)
    require(report["passed"], "Paired comparison or owned-process cleanup failed")


if __name__ == "__main__":
    main()

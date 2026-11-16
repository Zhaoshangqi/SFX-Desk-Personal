import argparse
import hashlib
import json
import os
import queue
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np

from verify_packaged_history import JsonlWorker, require


def receive_next(worker, timeout=60):
    require(worker.reader is None or not worker.reader.is_alive(), "A previous response reader is still active")
    received = queue.Queue(maxsize=1)
    worker.reader = threading.Thread(target=worker._read_frame, args=(received,), daemon=True)
    worker.reader.start()
    try:
        frame = received.get(timeout=timeout)
    except queue.Empty as error:
        raise TimeoutError("Concurrent storage/search response timed out") from error
    worker.reader.join(timeout=1)
    require(not worker.reader.is_alive(), "Concurrent response reader did not stop")
    if isinstance(frame, BaseException):
        raise frame
    response = json.loads(frame.decode("utf-8"))
    require(response.get("version") == 1 and response.get("id") in worker.requests and response["id"] not in worker.consumed, "Unknown or duplicate concurrent response")
    worker.consumed.add(response["id"])
    require("error" not in response and "result" in response, f"Concurrent request failed: {response.get('error')}")
    return response["id"], response["result"]


def main():
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Compare two owned packaged Workers on isolated catalog copies without loading models or source audio")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=20)
    arguments = parser.parse_args()
    require(20 <= arguments.repetitions <= 30, "Use 20 to 30 bounded repetitions")
    catalog = arguments.catalog.resolve()
    require(catalog.is_relative_to(project / ".cache") and catalog.name == "app.sqlite3", "Catalog source must be an existing owned QA database")
    packages = {"baseline": arguments.baseline.resolve(), "candidate": arguments.candidate.resolve()}
    for portable in packages.values():
        require(portable.is_relative_to(project / "portable-candidates"), "Packages must be existing side-by-side candidates")
    directory = project / ".cache" / ("tree-catalog-benchmark-" + uuid.uuid4().hex)
    directory.mkdir()
    models = directory / "empty-models"
    models.mkdir()
    report = {"version": 1, "passed": False, "qaRoot": str(directory), "sourceCatalog": str(catalog), "runs": {},
              "limits": "Sequential packages, warm keywords/browse; one candidate save/keyword overlap sample. No inference, source-audio IO, scan concurrency, original SoundSeeker or human relevance comparison. Background system load not controlled."}
    summaries = {}
    owned = []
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
                               SFX_MODEL_ROOT=str(models), SFX_FFMPEG=str(models / "missing.exe"), OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
            worker = JsonlWorker([str(executable), "--data", str(data), "--models", str(models)], directory, environment, label)
            owned.append(worker)
            worker.request("health", timeout=60)
            run = {"files": count, "workerSha256": hashlib.sha256(executable.read_bytes()).hexdigest(), "queries": {}}
            summaries[label] = {}
            for query in ["", "metal", "door", "wind", "boom"]:
                params = {"query": query, "mode": "keyword", "limit": 50}
                first_started = time.perf_counter()
                first = worker.request("search", params, timeout=60)
                first_wall = (time.perf_counter() - first_started) * 1000
                expected = {"total": first["total"], "rows": first["results"]}
                summaries[label][query] = expected
                wall = []
                service = []
                for iteration in range(arguments.repetitions):
                    started = time.perf_counter()
                    result = worker.request("search", params, timeout=60)
                    wall.append((time.perf_counter() - started) * 1000)
                    service.append(result["elapsedMs"])
                    require({"total": result["total"], "rows": result["results"]} == expected, f"Unstable keyword results: {label}/{query}/{iteration}")
                run["queries"][query or "<browse>"] = {"total": first["total"], "samples": arguments.repetitions,
                    "firstRequestWallMs": first_wall, "firstRequestServiceMs": first["elapsedMs"],
                    "wallMedianMs": float(np.median(wall)), "wallP95Ms": float(np.percentile(wall, 95)),
                    "serviceMedianMs": float(np.median(service)), "serviceP95Ms": float(np.percentile(service, 95)),
                    "wallMs": wall, "serviceMs": service,
                    "firstPageSha256": hashlib.sha256(json.dumps(expected, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
            if label == "candidate":
                source = worker.request("search", {"query": "", "mode": "keyword", "limit": 1}, timeout=60)
                node_id = str(uuid.uuid4())
                started = time.perf_counter()
                save_id = worker.send("save_search_node", {"node_id": node_id, "session_id": source["sessionId"]})
                keyword_id = worker.send("search", {"query": "metal", "mode": "keyword", "limit": 50})
                completions = {}
                order = []
                for reply_index in range(2):
                    response_id, response = receive_next(worker)
                    method = "save" if response_id == save_id else "keyword" if response_id == keyword_id else None
                    require(method is not None, "Unexpected overlap response ID")
                    order.append(method)
                    completions[method] = {"wallMs": (time.perf_counter() - started) * 1000, "response": response}
                require(completions["save"]["response"]["id"] == node_id and completions["save"]["response"]["total"] == count, "Overlap save lost complete membership")
                found = completions["keyword"]["response"]
                require({"total": found["total"], "rows": found["results"]} == summaries[label]["metal"], "Overlap changed keyword results")
                run["concurrentSaveProbe"] = {"members": count, "completionOrder": order,
                    "saveWallMs": completions["save"]["wallMs"], "keywordWallMs": completions["keyword"]["wallMs"],
                    "keywordBeforeSave": order[0] == "keyword", "completeScopeSaved": True, "keywordRowsUnchanged": True}
            worker.eof()
            worker.cleanup()
            report["runs"][label] = run
        require(summaries["baseline"] == summaries["candidate"], "Candidate changed keyword first-page records, scores, order or complete counts")
        report["firstPagesAndCompleteCountsEqual"] = True
        report["passed"] = True
    finally:
        for worker in owned:
            worker.cleanup()
        report["processes"] = [worker.record for worker in owned]
        report["passed"] = report["passed"] and len(owned) == 2 and all(worker.record["exited"] and worker.record["readerStopped"] and worker.record["exitCode"] == 0 for worker in owned)
        report_path = directory / "report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(report_path)
    require(report["passed"], "Owned workers did not exit normally")
    print(json.dumps({"passed": report["passed"], "firstPagesAndCompleteCountsEqual": report["firstPagesAndCompleteCountsEqual"], "processes": len(owned)}))


if __name__ == "__main__":
    main()

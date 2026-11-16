import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid

from sfx_model_kit.desktop_store import digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--portable", type=Path, required=True)
    parser.add_argument("--qa", type=Path, required=True)
    parser.add_argument("--report-name", default="packaged-import-report.json")
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    portable = arguments.portable.resolve()
    qa = arguments.qa.resolve()
    if not portable.is_relative_to(project / "portable-candidates") or not qa.is_relative_to(project / ".cache"):
        parser.error("Use an owned candidate and isolated QA profile")
    if Path(arguments.report_name).name != arguments.report_name or not arguments.report_name.endswith(".json"):
        parser.error("Report name must be a JSON filename without a directory")
    report_path = qa / arguments.report_name
    log_path = report_path.with_suffix(".worker.log")
    if report_path.exists() or log_path.exists():
        parser.error("Verification evidence already exists; choose a fresh report name")
    baseline = json.loads((qa / "report.json").read_text(encoding="utf-8"))
    source = Path(baseline["source"])
    assert source.is_relative_to(project / "personal-data")
    configuration = json.loads((portable / "data-location.json").read_text(encoding="utf-8"))
    assert configuration == {"version": 1, "dataRoot": str(project / "personal-data" / "default")}
    assert (Path(configuration["dataRoot"]) / "app.sqlite3").is_file()
    models = portable / "resources" / "models"
    environment = dict(os.environ, PYTHONPATH="", PYTHONHOME="", TEMP=str(qa), TMP=str(qa), SFX_MODEL_ROOT=str(models))
    worker = portable / "resources" / "worker" / "sfx-worker.exe"
    with log_path.open("x", encoding="utf-8") as log:
        process = subprocess.Popen([str(worker), "--data", str(qa / "data"), "--models", str(models)], cwd=qa,
                                   env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                                   encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = queue.Queue()

        def read_responses():
            for line in process.stdout:
                output.put(line)
            output.put(None)

        threading.Thread(target=read_responses, daemon=True).start()

        def request(method, params=None):
            identifier = uuid.uuid4().hex
            process.stdin.write(json.dumps({"version": 1, "id": identifier, "method": method, "params": params or {}}) + "\n")
            process.stdin.flush()
            line = output.get(timeout=180)
            assert line, "Packaged worker exited before replying"
            response = json.loads(line)
            assert response["id"] == identifier and "error" not in response, response
            return response["result"]

        try:
            health = request("health")
            assert health["dataRoot"] == str(qa / "data")
            assert (health["files"], health["vectors"]) == (157738, 157518)
            assert health["importedLibraries"][0]["sourceLibraryId"] == "79af96f49f1c07e2"
            facets = request("facets")
            assert len(facets["categories"]) == 639 and all(row["categoryZh"] and row["subcategoryZh"] for row in facets["categories"])
            started = time.perf_counter()
            imported = request("import_index", {"source": str(source), "source_models": str(models)})
            elapsed = time.perf_counter() - started
            assert imported["reused"] and imported["generationId"] == baseline["runs"][0]["result"]["generationId"]
            process.stdin.close()
            assert process.wait(timeout=30) == 0
            report = {"portable": str(portable), "appSha256": digest(portable / "SFX Desk Personal.exe"), "workerSha256": digest(worker),
                      "dataLocation": configuration, "health": health, "translatedFacetRows": len(facets["categories"]),
                      "unchangedImportSeconds": elapsed, "import": imported, "cleanExit": True,
                      "actualPersonalProfileUsedByWorker": False, "desktopUiLaunched": False}
            with report_path.open("x", encoding="utf-8") as report_file:
                report_file.write(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps(report, ensure_ascii=False, indent=2))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)


if __name__ == "__main__":
    main()

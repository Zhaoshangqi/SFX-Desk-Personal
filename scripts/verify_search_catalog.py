import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

from verify_organization_ui import sha256


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    source = portable / "data/app.sqlite3"
    qa = project / ".cache" / ("search-catalog-" + uuid.uuid4().hex)
    data = qa / "data"
    data.mkdir(parents=True)
    print("Creating read-only SQLite snapshot of the personal catalog; no original SoundSeeker access", flush=True)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(data / "app.sqlite3") as destination:
            original.backup(destination)
            expected = destination.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0]
            vectors = destination.execute("SELECT count(DISTINCT v.file_id) FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1").fetchone()[0]
            for row in destination.execute("SELECT matrix_path FROM vector_generations WHERE state='active'"):
                assert Path(row[0]).resolve().is_relative_to((portable / "data").resolve())
    worker = portable / "resources/worker/sfx-worker.exe"
    environment = dict(os.environ, PYTHONPATH="", PYTHONHOME="", TEMP=str(qa), TMP=str(qa))
    report = {"qaRoot": str(qa), "workerSha256": sha256(worker), "expectedFiles": expected, "expectedVectors": vectors, "passed": False}
    with (qa / "worker.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(worker), "--data", str(data), "--models", str(portable / "resources/models")],
            cwd=qa, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        def request(**params):
            request_id = str(uuid.uuid4())
            started = time.perf_counter()
            process.stdin.write(json.dumps({"version": 1, "id": request_id, "method": "search", "params": params}) + "\n")
            process.stdin.flush()
            response = json.loads(process.stdout.readline())
            assert response["id"] == request_id and "error" not in response, response
            result = response["result"]
            print(json.dumps({"params": params, "total": result["total"], "elapsedMs": result["elapsedMs"]}), flush=True)
            return result, round((time.perf_counter() - started) * 1000)
        try:
            first, cold_wall = request(sort="random", limit=200)
            assert first["total"] == expected and first["totalIsExact"]
            page, page_wall = request(session_id=first["sessionId"], offset=200, limit=200)
            assert not {item["id"] for item in first["results"]} & {item["id"] for item in page["results"]}
            repeat, unused_wall = request(session_id=first["sessionId"], limit=200)
            assert repeat["results"] == first["results"]
            keyword, keyword_wall = request(query="metal door", mode="keyword", sort="name", limit=200)
            assert keyword["total"] > 0 and keyword["totalIsExact"]
            names = [item["fileName"].casefold() for item in keyword["results"]]
            assert names == sorted(names)
            semantic, semantic_wall = request(query="a heavy metal door slams shut", mode="semantic", limit=200)
            assert semantic["total"] == vectors and not semantic["warning"]
            semantic_page, semantic_page_wall = request(session_id=semantic["sessionId"], offset=200, limit=200)
            assert semantic_page["total"] == vectors
            refined, refine_wall = request(query="metal door", mode="keyword", within_session=semantic["sessionId"], sort="duration")
            assert refined["scopeTotal"] == vectors and refined["withinResults"]
            durations = [item["durationMs"] for item in refined["results"] if item["durationMs"] is not None]
            assert durations == sorted(durations)
            report.update(passed=True, randomCount=first["total"], keywordCount=keyword["total"], semanticCount=semantic["total"], refinedCount=refined["total"],
                timingsMs={"startupAndRandom": cold_wall, "randomPage": page_wall, "keywordName": keyword_wall, "coldSemantic": semantic_wall, "semanticPage": semantic_page_wall, "refineDuration": refine_wall},
                note="Single sequential samples on a copied personal database while regression tests may be running; not p95, quality or listening acceptance. Existing personal vectors read only; no source audio opened.")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
            report["workerExitCode"] = process.returncode
            (project / "reports/search-catalog-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    assert report["passed"] and process.returncode == 0, report
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

import argparse
import cProfile
import hashlib
import json
import pstats
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]
QA_DATA = PROJECT / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data"


def profile_child(mode, custom_queries=None, sort=None):
    sys.path.insert(0, str(PROJECT / "src"))
    from sfx_model_kit.desktop_service import DesktopService

    database = QA_DATA / "app.sqlite3"
    if not database.is_file() or not database.resolve().is_relative_to(QA_DATA.resolve()):
        raise ValueError("The existing isolated QA database is required")
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        counts = {
            "files": connection.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0],
            "vectors": connection.execute("SELECT count(DISTINCT v.file_id) FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1").fetchone()[0],
        }
        matrices = [Path(row[0]).resolve() for row in connection.execute("SELECT matrix_path FROM vector_generations WHERE state='active'")]
    permitted_vectors = (PROJECT / "portable/SFX Desk Personal/data").resolve()
    if any(not path.is_relative_to(permitted_vectors) and not path.is_relative_to(QA_DATA.resolve()) for path in matrices):
        raise ValueError("Unexpected vector path; never profile original SoundSeeker data")
    before_stats = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}
    started = time.perf_counter()
    service = DesktopService(QA_DATA, PROJECT / "portable/SFX Desk Personal/resources/models")
    setup_ms = (time.perf_counter() - started) * 1000
    queries = custom_queries or (["metal door", "wind", "water"] if mode == "keyword" else [
        "a heavy metal door slams shut", "wind blowing through trees", "water splashing in a pool"])
    samples = []

    def measure(label, **params):
        plans = {}
        from sfx_model_kit import desktop_service
        original_connect = desktop_service.connect
        from contextlib import contextmanager

        class ObservedConnection:
            def __init__(self, connection):
                self.connection = connection

            def execute(self, statement, parameters=()):
                if statement.startswith("SELECT"):
                    plans.setdefault(statement, parameters)
                return self.connection.execute(statement, parameters)

        @contextmanager
        def observed_connect(path):
            with original_connect(path) as connection:
                yield ObservedConnection(connection)

        desktop_service.connect = observed_connect
        profiler = cProfile.Profile()
        started = time.perf_counter()
        try:
            profiler.enable()
            result = service.search(**params)
            profiler.disable()
        finally:
            desktop_service.connect = original_connect
        wall_ms = (time.perf_counter() - started) * 1000
        stats = pstats.Stats(profiler)
        functions = []
        for (filename, line, name), (primitive, calls, own, cumulative, callers) in stats.stats.items():
            functions.append({"function": f"{Path(filename).name}:{line}:{name}", "calls": calls,
                              "selfMs": round(own * 1000, 3), "cumulativeMs": round(cumulative * 1000, 3)})
        functions.sort(key=lambda row: -row["cumulativeMs"])
        query_plans = []
        with original_connect(database) as connection:
            for statement, parameters in plans.items():
                query_plans.append({"sql": statement, "plan": [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + statement, parameters)]})
        snapshot = service.search_sessions.get(result["sessionId"])
        samples.append({"label": label, "params": params, "wallMs": round(wall_ms, 3),
                        "elapsedMs": result["elapsedMs"], "total": result["total"], "warning": result["warning"],
                        "membershipSha256": hashlib.sha256(str(sorted(snapshot.rows["id"])).encode()).hexdigest(),
                        "orderedRowsSha256": hashlib.sha256(snapshot.rows.tobytes()).hexdigest(),
                        "profile": functions[:22], "sqlPlans": query_plans})
        return result

    try:
        for index, query in enumerate(queries):
            measure("process-cold" if index == 0 else f"warm-new-query-{index}", query=query, mode=mode,
                    sort=sort or ("name" if mode == "keyword" else "relevance"), limit=200)
        first = measure("warm-repeat-query", query=queries[0], mode=mode,
                        sort=sort or ("name" if mode == "keyword" else "relevance"), limit=200)
        page = measure("token-page", session_id=first["sessionId"], offset=200, limit=200)
        repeated = service.search(session_id=first["sessionId"], offset=200, limit=200)
        assert repeated["results"] == page["results"]
        assert not {row["id"] for row in page["results"]} & {row["id"] for row in first["results"]}
        if mode == "semantic":
            assert all(sample["total"] == counts["vectors"] and not sample["warning"] for sample in samples)
            refined = measure("parent-refinement", query="metal door", mode="keyword", sort="duration",
                              within_session=first["sessionId"], limit=200)
            assert refined["scopeTotal"] == counts["vectors"]
    finally:
        service.close()
    assert before_stats == {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}
    return {"mode": mode, "counts": counts, "setupMs": round(setup_ms, 3), "vectorStatsUnchanged": True, "samples": samples}


def main():
    parser = argparse.ArgumentParser(description="Profile search against the one authorized QA copy; JSON on stdout only")
    parser.add_argument("--child", choices=("keyword", "semantic"))
    parser.add_argument("--label", default="sample")
    parser.add_argument("--query", action="append")
    parser.add_argument("--sort", choices=("name", "relevance", "duration"))
    arguments = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if arguments.child:
        print(json.dumps(profile_child(arguments.child, arguments.query, arguments.sort)))
        return
    runs = []
    for mode in ("keyword", "semantic"):
        completed = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--child", mode],
                                   capture_output=True, text=True, encoding="utf-8", check=True, timeout=600)
        runs.append(json.loads(completed.stdout))
    print(json.dumps({"label": arguments.label, "qaData": str(QA_DATA), "python": sys.version,
                      "method": "Separate process per mode; cold means new service/runtime, not flushed OS disk cache. cProfile enabled for every sample; cumulative segments overlap. Models verified normally; source audio unopened, personal matrices read-only. Query plans collected after timing. Samples are not p95; no packaged/native or concurrent-worker measurement.",
                      "runs": runs}, indent=2))


if __name__ == "__main__":
    main()

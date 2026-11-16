import argparse
from contextlib import closing
import cProfile
import json
from pathlib import Path
import pstats
import sqlite3
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--label", required=True)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    profile = (project / arguments.profile).resolve(strict=True)
    if profile.drive.lower() != "e:" or not profile.is_relative_to(project / ".cache"):
        raise ValueError("Startup profiling requires an existing isolated E-drive cache profile")
    if not arguments.label.replace("-", "").isalnum():
        raise ValueError("Use an alphanumeric report label")
    output = profile / (arguments.label + ".json")
    if output.exists():
        raise ValueError("Refusing to overwrite startup evidence")
    database = profile / "app.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        versions = connection.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    stages = {}
    started = time.perf_counter()
    from sfx_model_kit import desktop_service
    stages["moduleImportMs"] = (time.perf_counter() - started) * 1000
    original_initialize = desktop_service.initialize

    def initialize(path):
        started = time.perf_counter()
        try:
            return original_initialize(path)
        finally:
            stages["initializeMs"] = (time.perf_counter() - started) * 1000

    desktop_service.initialize = initialize
    profiler = cProfile.Profile()
    service = None
    profiler.enable()
    try:
        started = time.perf_counter()
        service = desktop_service.DesktopService(profile, project / "models")
        stages["serviceConstructionMs"] = (time.perf_counter() - started) * 1000
        print(json.dumps(stages), flush=True)
        started = time.perf_counter()
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            libraries = connection.execute(
                "SELECT id,name,root_path,status,file_count,failed_count FROM libraries ORDER BY name COLLATE NOCASE"
            ).fetchall()
        stages["librarySummarySqlMs"] = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        health = service.health()
        stages["firstHealthMs"] = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        result = service.search(query="", mode="keyword", limit=200)
        stages["firstBrowseMs"] = (time.perf_counter() - started) * 1000
        stages["sequentialFirstCatalogMs"] = sum(stages[name] for name in (
            "moduleImportMs", "serviceConstructionMs", "librarySummarySqlMs", "firstHealthMs", "firstBrowseMs"
        ))
        assert service.runtime is None and service.model_hashes is None and service.translator is None
        assert service.jobs.thread is None
        profiler.disable()
        statistics = pstats.Stats(profiler)
        hottest = sorted(statistics.stats.items(), key=lambda entry: entry[1][3], reverse=True)[:30]
        report = {"profile": str(profile), "schemaVersionsBefore": versions, "stages": stages,
                  "libraries": len(libraries), "counts": {name: health[name] for name in ("files", "vectors")},
                  "total": result["total"], "pageIds": [row["id"] for row in result["results"]],
                  "hottest": [{"function": str(key), "calls": value[1],
                  "totalSeconds": value[2], "cumulativeSeconds": value[3]} for key, value in hottest],
                  "scope": "Fresh service in an existing isolated profile; OS caches not flushed; cProfile enabled. "
                           "No app, models, audio scan, warmup, or frontend rendering. Sequential stage sum is not UI latency."}
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in report.items() if key not in ("pageIds", "hottest")}), flush=True)
        statistics.strip_dirs().sort_stats("cumulative").print_stats(20)
    finally:
        profiler.disable()
        desktop_service.initialize = original_initialize
        if service is not None:
            service.close()


if __name__ == "__main__":
    main()

import argparse
import cProfile
import json
import pstats
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True, type=Path)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    directory = root / ".cache" / ("tree-catalog-profile-" + uuid.uuid4().hex)
    directory.mkdir()
    models = directory / "empty-models"
    models.mkdir()
    with closing(sqlite3.connect(arguments.catalog.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(directory / "app.sqlite3")) as destination:
            source.backup(destination)
    sys.path.insert(0, str(root / "src"))
    from sfx_model_kit.desktop_service import DesktopService

    service = DesktopService(directory, models)
    samples = []
    profiler = cProfile.Profile()
    try:
        for iteration in range(12):
            started = time.perf_counter()
            response = service.search(query="", mode="keyword", limit=50)
            sample = {"iteration": iteration, "wallMs": (time.perf_counter() - started) * 1000,
                      "serviceMs": response["elapsedMs"], "total": response["total"]}
            samples.append(sample)
            print(json.dumps(sample), flush=True)
        profiler.enable()
        response = service.search(query="", mode="keyword", limit=50)
        profiler.disable()
    finally:
        profiler.disable()
        service.close()
    profiler.dump_stats(str(directory / "browse.prof"))
    stats = pstats.Stats(profiler)
    functions = []
    for identity, values in sorted(stats.stats.items(), key=lambda entry: entry[1][3], reverse=True)[:25]:
        functions.append({"file": identity[0], "line": identity[1], "function": identity[2],
                          "primitiveCalls": values[0], "calls": values[1], "selfSeconds": values[2],
                          "cumulativeSeconds": values[3]})
    report = {"qaRoot": str(directory), "samples": samples, "profile": functions,
              "modelDirectoryEmpty": not any(models.iterdir()), "sourceCatalogReadOnly": True,
              "limits": "Source Python process, warm browse; profiling overhead and background load are uncontrolled. No original app or model inference."}
    report_path = directory / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report_path, flush=True)


if __name__ == "__main__":
    main()

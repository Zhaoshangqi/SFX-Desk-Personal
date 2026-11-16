import argparse
from contextlib import closing
import cProfile
import json
from pathlib import Path
import pstats
import sqlite3
import time

from sfx_model_kit.desktop_service import DesktopService


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--copy-from")
    parser.add_argument("--compare-to")
    parser.add_argument("--warmup", action="store_true")
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    profile = (root / arguments.profile).resolve()
    if not profile.is_relative_to(root / ".cache"):
        raise ValueError("Profiling must use an isolated E-drive cache profile")
    profile.mkdir(parents=True, exist_ok=True)
    if arguments.copy_from:
        source_root = (root / arguments.copy_from).resolve()
        for name in ("app.sqlite3", "semantic-text-v1.sqlite3"):
            destination_path = profile / name
            if destination_path.exists():
                raise ValueError("Refusing to overwrite an existing profile")
            with closing(sqlite3.connect((source_root / name).as_uri() + "?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(destination_path)) as destination:
                    source.backup(destination)
                    if name.startswith("semantic"):
                        destination.execute("UPDATE binding SET database_path=?", (str(profile / "app.sqlite3"),))
                        destination.commit()
    service = DesktopService(profile, root / "models")
    if arguments.warmup:
        started = time.perf_counter()
        service.start_search_warmup(delay_seconds=0)
        dispatch_seconds = time.perf_counter() - started
        while service.search_warmup.status()["state"] not in ("ready", "partial", "cancelled"):
            if time.perf_counter() - started > 120:
                service.close()
                raise TimeoutError("Search warmup did not finish")
            time.sleep(.05)
        preparation = {"dispatchSeconds": dispatch_seconds, "preparationSeconds": time.perf_counter() - started,
                       "status": service.search_warmup.status(), "includesModelLoad": True}
        (profile / (arguments.label + "-preparation.json")).write_text(json.dumps(preparation, indent=2), encoding="utf8")
        assert preparation["status"]["state"] == "ready", preparation
        print(json.dumps(preparation), flush=True)
    stages = {}

    def observe(owner, name, label):
        original = getattr(owner, name)

        def measured(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                stages[label] = stages.get(label, 0) + time.perf_counter() - started

        setattr(owner, name, measured)

    for owner, name, label in (
        (service, "translate", "translation"),
        (service, "models", "modelStartup"),
        (service, "_semantic", "vectorSearch"),
        (service, "_search_page", "hydratePage"),
        (service.semantic_text_index, "search", "bm25Total"),
        (service.semantic_text_index, "_sync", "bm25Sync"),
        (service.identity_cache, "capture", "identityCapture"),
        (service.search_sessions, "prepare", "snapshotPrepare"),
        (service.organization, "record_search", "historyWrite"),
        (service.primary_eligibility_cache, "eligible_ids", "primaryEligibility"),
    ):
        observe(owner, name, label)
    report = []
    try:
        for query in ("armor", "The spiders fire.", "蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "armor", "蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声"):
            stages.clear()
            started = time.perf_counter()
            result = service.search(query, limit=200)
            entry = {"query": query, "seconds": time.perf_counter() - started, "stages": dict(stages), "total": result["total"], "translatedQuery": result.get("translatedQuery"), "top": [{key: row[key] for key in ("id", "fileName", "score", "semanticScore", "keywordScore")} for row in result["results"][:50]]}
            report.append(entry)
            print(json.dumps({**entry, "top": entry["top"][:1]}, ensure_ascii=False), flush=True)
            (profile / (arguments.label + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        profiler = cProfile.Profile()
        profiler.runcall(service.search, "armor", limit=200)
        profiler.dump_stats(str(profile / (arguments.label + ".pstats")))
        pstats.Stats(profiler).strip_dirs().sort_stats("cumulative").print_stats(40)
        if arguments.compare_to:
            baseline = json.loads((profile / arguments.compare_to).read_text(encoding="utf8"))
            if len(baseline) != len(report):
                raise AssertionError("Query coverage changed")
            for previous, current in zip(baseline, report):
                for key in ("query", "translatedQuery", "total", "top"):
                    if previous[key] != current[key]:
                        raise AssertionError("Search parity changed: " + current["query"] + " / " + key)
            print("PARITY: all seven query runs retain exact top-50 IDs, scores, translations and full result counts", flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

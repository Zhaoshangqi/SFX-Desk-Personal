import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.search_tree import catalog_read


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (root / arguments.output).resolve()
    if not output.is_relative_to(root / ".cache"):
        raise ValueError("Repair verification must stay in the project cache")
    output.mkdir(parents=True, exist_ok=False)
    database = root / "personal-data/default/app.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(output / "app.sqlite3")) as destination:
            source.backup(destination)
    reference = json.loads((root / ".cache/spider-query-reference-5f4159cc0cdb4208a19891beb8f59db7/report.json").read_text(encoding="utf8"))
    expected = {case["query"]: [row["id"] for row in case["savedResults"]] for case in reference["cases"]}
    armor = json.loads((root / ".cache/original-armor-query-20260909-eabdc43c5225/armor-query-evidence.json").read_text(encoding="utf8"))
    expected["armor"] = armor["saved_result_file_ids"]
    report = {"dataSource": str(database), "candidate": str(output), "queries": []}
    service = DesktopService(output, root / "models")
    try:
        for query in ["armor", "The spiders fire.", "蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "armor"]:
            started = time.perf_counter()
            result = service.search(query, mode="hybrid", limit=50)
            with catalog_read(service.database) as connection:
                identities = dict(connection.execute("SELECT file_id,source_id FROM audio_details"))
            top = [{"sourceId": identities[row["id"]], "fileName": row["fileName"], "score": row["score"],
                    "semantic": row["semanticScore"], "text": row["keywordScore"]} for row in result["results"]]
            actual = [row["sourceId"] for row in top]
            reference_ids = expected.get(query, [])
            entry = {"query": query, "elapsedSeconds": time.perf_counter() - started, "total": result["total"],
                     "translatedQuery": result.get("translatedQuery"), "warning": result["warning"],
                     "retrieval": result["retrieval"], "cache": dict(service.semantic_text_index.statistics),
                     "referenceAvailable": bool(reference_ids),
                     "samePositionTop50": sum(first == second for first, second in zip(actual, reference_ids)) if reference_ids else None,
                     "overlapTop50": len(set(actual) & set(reference_ids)) if reference_ids else None, "top": top}
            report["queries"].append(entry)
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
            print(json.dumps({**entry, "top": top[:5]}, ensure_ascii=False), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

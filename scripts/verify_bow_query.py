import argparse
import json
import time
from pathlib import Path

from sfx_model_kit.desktop_service import DesktopService


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output", required=True)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    profile = (root / arguments.profile).resolve()
    output = (root / arguments.output).resolve()
    if not profile.is_relative_to(root / ".cache") or not output.is_relative_to(root / ".cache"):
        raise ValueError("Use an isolated cache profile and output")
    if not (profile / "app.sqlite3").is_file() or output.exists():
        raise ValueError("Existing isolated profile and fresh output required")
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"profile": str(profile), "mode": "hybrid", "queries": []}
    service = DesktopService(profile, root / "models")
    try:
        for query in ["弓箭", "Archers", "bow and arrow shoot", "蛛丝发射", "armor",
                      "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "弓箭"]:
            started = time.perf_counter()
            result = service.search(query, mode="hybrid", limit=50)
            entry = {"query": query, "elapsedSeconds": time.perf_counter() - started,
                     "total": result["total"], "translatedQuery": result.get("translatedQuery"),
                     "warning": result["warning"], "retrieval": result["retrieval"],
                     "top": [{key: row.get(key) for key in
                              ("id", "fileName", "score", "semanticScore", "keywordScore")}
                             for row in result["results"]]}
            report["queries"].append(entry)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
            print(json.dumps({**entry, "top": entry["top"][:16]}, ensure_ascii=True), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

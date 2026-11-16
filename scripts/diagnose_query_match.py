import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
import time
import uuid

from quality_source_snapshot import capture_sqlite_snapshot
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest


QUERY = "FPS游戏中主角修甲时铁板与衣服接触摩擦声"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default=QUERY)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    source = project / ".cache/import-usability-e7555dd7647943abb0b70a8920148b34/data/app.sqlite3"
    root = project / ".cache" / ("query-match-" + uuid.uuid4().hex)
    data = root / "data"
    data.mkdir(parents=True)
    capture = capture_sqlite_snapshot(source, data / "app.sqlite3")
    service = DesktopService(data, project / "models")
    report = {"query": arguments.query, "qaRoot": str(root), "sourceCapture": capture, "originalResultCount": 1684,
              "originalScreenshotIsPartial": True, "cases": [], "exactOriginalParity": False}
    try:
        print("qaRoot=" + str(root), flush=True)
        translation = service.translate(arguments.query)
        report["translation"] = translation
        print(json.dumps(translation, ensure_ascii=False), flush=True)
        for mode in ("semantic", "hybrid", "keyword"):
            started = time.perf_counter()
            result = service.search(arguments.query, mode=mode, sort="relevance", filters={}, limit=25)
            case = {"mode": mode, "seconds": time.perf_counter() - started, "total": result["total"],
                    "translatedQuery": result.get("translatedQuery"), "warning": result.get("warning"),
                    "top": [{key: row.get(key) for key in ("id", "fileName", "score", "semanticScore", "keywordScore", "ucsCatid")} for row in result["results"]]}
            snapshot = service.search_sessions.get(result["sessionId"])
            with connect(service.database) as connection:
                expected = {row[0]: row[1] for row in connection.execute("SELECT id,file_name FROM audio_files WHERE file_name LIKE '%Armor Plate Iron Bodyfall%' OR file_name LIKE '%Plate Armor Steel Handling%' OR file_name LIKE '%Full Plate Drag%'")}
            case["referenceFamilyRanks"] = [{"rank": index + 1, "fileName": expected[int(row["id"])], "semanticScore": float(row["semantic"])}
                                            for index, row in enumerate(snapshot.rows) if int(row["id"]) in expected]
            report["cases"].append(case)
            print(json.dumps(case, ensure_ascii=False), flush=True)
        report["sourceUnchanged"] = digest(source) == capture["files"][""]["sha256"]
        assert report["sourceUnchanged"]
        (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("report=" + str(root / "report.json"), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

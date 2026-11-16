import json
from pathlib import Path
import sqlite3
import uuid

from quality_source_snapshot import capture_sqlite_snapshot


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / ".cache" / ("spider-query-reference-" + uuid.uuid4().hex)
    snapshot = output / "user_data.db"
    capture = capture_sqlite_snapshot(Path("D:/seekersuoyin/user_data.db"), snapshot)
    library = root / ".cache/original-query-contract-20260909-readonly/library.db"
    report = {"capture": capture, "librarySnapshot": str(library), "cases": []}
    with sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True) as history:
        history.execute("PRAGMA query_only=ON")
        history.row_factory = sqlite3.Row
        with sqlite3.connect(library.as_uri() + "?mode=ro&immutable=1", uri=True) as catalog:
            catalog.row_factory = sqlite3.Row
            for query in ("蛛丝发射", "The spiders fire.", "The spiders fire"):
                row = history.execute("SELECT id,query,translated_query,result_count,created_at,result_file_ids,result_type FROM search_history WHERE query=? ORDER BY id DESC LIMIT 1", (query,)).fetchone()
                case = {"query": query, "history": dict(row) if row else None, "savedResults": []}
                if row:
                    identifiers = json.loads(case["history"].pop("result_file_ids") or "[]")
                    for identifier in identifiers:
                        item = catalog.execute("SELECT id,file_name,is_primary,vector_state FROM audio_files WHERE id=?", (identifier,)).fetchone()
                        case["savedResults"].append(dict(item) if item else {"id": identifier, "missingFromPinnedCatalog": True})
                report["cases"].append(case)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(output / "report.json"), "cases": [{"query": case["query"], "history": case["history"], "top": case["savedResults"][:3]} for case in report["cases"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

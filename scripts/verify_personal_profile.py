import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from sfx_model_kit.desktop_service import DesktopService


def saved_records(root):
    snapshots = {}
    selected = ("favorites", "file_tags", "saved_searches", "collections", "playlist_items", "library_favorites",
                "interaction_history", "user_search_history", "search_history", "path_aliases", "app_settings")
    for name in ("app.sqlite3", "search-tree.sqlite3", "search-history.sqlite3"):
        path = root / name
        if not path.exists():
            continue
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for table in tables:
                if name == "app.sqlite3" and table not in selected:
                    continue
                quoted = '"' + table.replace('"', '""') + '"'
                rows = sorted(json.dumps(tuple(row), ensure_ascii=False, default=repr) for row in connection.execute("SELECT * FROM " + quoted))
                snapshots[name + ":" + table] = {"rows": len(rows), "sha256": hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()}
    return snapshots


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    data = arguments.data.resolve()
    if not data.is_relative_to(project / "personal-data") or not (data / "profile-copy-report.json").exists():
        parser.error("Verify only a prepared owned personal profile")
    before = saved_records(data)
    health_results = []
    for _ in range(2):
        service = DesktopService(data, arguments.models.resolve())
        try:
            health = service.health()
            categories = service.facets()["categories"]
            assert health["files"] == 157738 and health["vectors"] == 157518
            assert len(health["importedLibraries"]) == 1
            assert health["importedLibraries"][0]["sourceLibraryId"] == "79af96f49f1c07e2"
            assert len(categories) == 639 and all(row["categoryZh"] and row["subcategoryZh"] for row in categories)
            health_results.append(health)
        finally:
            service.close()
    after = saved_records(data)
    assert before == after, "Saved personal records changed during migration/restart checks"
    report = {"dataRoot": str(data), "healthChecks": health_results, "savedRecordsBefore": before, "savedRecordsPreserved": True,
              "translatedFacetRows": len(categories), "workerServiceRestarts": 2, "nativeUiLaunched": False}
    (project / ".cache" / "personal-profile-verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key not in ("healthChecks", "savedRecordsBefore")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

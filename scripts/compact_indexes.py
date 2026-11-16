import argparse
from contextlib import closing, ExitStack
import json
from pathlib import Path
import sqlite3
import uuid

from sfx_model_kit.data_ownership import DESKTOP_LEASE, WORKER_LEASE, open_lease
from sfx_model_kit.index_compaction import compact_library


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    root = arguments.data.resolve(strict=True)
    if root.drive.lower() != "e:":
        raise ValueError("Maintenance data must stay on E:")
    database = root / "app.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
        libraries = source.execute("SELECT l.id,l.name,count(*) FROM vector_generations g JOIN libraries l ON l.id=g.library_id WHERE g.state='active' AND g.row_count BETWEEN 1 AND 256 GROUP BY l.id HAVING count(*)>=64").fetchall()
        print(json.dumps({"apply": arguments.apply, "libraries": libraries}, ensure_ascii=False), flush=True)
        if not arguments.apply:
            return
        with ExitStack() as leases:
            leases.enter_context(open_lease(root / DESKTOP_LEASE))
            leases.enter_context(open_lease(root / WORKER_LEASE))
            if source.execute("SELECT count(*) FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling')").fetchone()[0]:
                raise ValueError("Pause all scans before offline maintenance")
            backup = root / "backups" / ("before-compaction-" + uuid.uuid4().hex + ".sqlite3")
            backup.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(backup)) as target:
                source.backup(target)
            print(json.dumps({"backup": str(backup)}), flush=True)
            for library_id, name, count in libraries:
                for attempt in range((count + 63) // 64):
                    result = compact_library(database, root, library_id)
                    print(json.dumps({"library": name, **result}, ensure_ascii=False), flush=True)
                    if result["state"] == "not_needed":
                        break


if __name__ == "__main__":
    main()

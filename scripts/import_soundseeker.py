import argparse
import json
import sqlite3
from pathlib import Path

from sfx_model_kit.desktop_store import import_soundseeker, initialize, verify_models


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--source-models", type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    args.data.mkdir(parents=True, exist_ok=True)
    database = args.data / "app.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    initialize(database)
    print("Verifying local and source model hashes", flush=True)
    hashes = verify_models(project / "models", args.source_models)
    print("Copying and validating completed index", flush=True)
    result = import_soundseeker(database, args.data, args.source, hashes)
    report = args.data / "last-import.json"
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from sfx_model_kit.desktop_store import initialize
from sfx_model_kit.data_ownership import WorkerOwnership


def counts(connection):
    tables = ("audio_files", "audio_details", "vector_rows", "vector_generations", "favorites", "file_tags",
              "search_history", "user_search_history", "playlists", "playlist_items", "collections")
    present = {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    return {table: connection.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in tables if table in present}


def upgrade(profile, backup):
    database = profile / "app.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        version = reader.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
        if version != 7:
            raise ValueError("Expected a schema7 profile before this upgrade")
        before = counts(reader)
        backup.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(backup)) as destination:
            reader.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed")
    initialize(database)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as reader:
        after = counts(reader)
        upgraded = reader.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
        if upgraded != 8 or before != after:
            raise AssertionError("Upgrade changed catalog membership or personal-record counts")
    result = {"database": str(database), "backup": str(backup), "schemaBefore": version, "schemaAfter": upgraded,
              "countsBefore": before, "countsAfter": after, "reimportRequired": False}
    backup.with_suffix(".receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--backup", required=True)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    profile = (root / arguments.profile).resolve()
    backup = (root / arguments.backup).resolve()
    if not any(profile.is_relative_to(root / folder) for folder in ("personal-data", ".cache")):
        raise ValueError("Only owned profiles may be upgraded")
    if not backup.is_relative_to(root) or backup.exists():
        raise ValueError("Use a new backup path inside the project")
    with closing(WorkerOwnership(profile)):
        result = upgrade(profile, backup)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

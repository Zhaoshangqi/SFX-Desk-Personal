import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import statistics
import time
import uuid

from sfx_model_kit.search_sessions import SearchSessions
from sfx_model_kit.search_tree import SearchTree, capture_signatures, catalog_read


class LegacyConnection:
    def __init__(self, connection, tree):
        self.connection = connection
        self.tree = tree

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, statement, *args):
        result = self.connection.execute(statement, *args)
        if statement.startswith("INSERT INTO chunks"):
            self.tree._budget(self.connection)
        return result


class LegacyTree(SearchTree):
    def _connect(self, **kwargs):
        return LegacyConnection(super()._connect(**kwargs), self)

    def _reserve_snapshot(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=200_000)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    output = args.output.resolve()
    root = Path(__file__).resolve().parents[1]
    if not output.is_relative_to(root / ".cache") or output.exists() or not 1 <= args.rows <= 300_000 or not 1 <= args.rounds <= 10:
        raise ValueError("Use a new project-cache output and bounded row/round counts")
    output.mkdir(parents=True)
    database = output / "catalog.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute("CREATE TABLE audio_files(id INTEGER PRIMARY KEY,library_id TEXT,path TEXT,size_bytes INTEGER,modified_ns INTEGER)")
        connection.executemany("INSERT INTO audio_files VALUES(?,'fixture',?,120,0)",
                               ((identifier, f"E:/synthetic/{identifier}.wav") for identifier in range(1, args.rows + 1)))
        connection.commit()
    sessions = SearchSessions()
    with catalog_read(database) as connection:
        signatures = capture_signatures(connection, range(1, args.rows + 1))
    snapshot = sessions.publish(sessions.prepare([(identifier, .5) for identifier in range(1, args.rows + 1)], {}, {},
        {"query": "benchmark"}, executed_options={"query": "benchmark", "mode": "hybrid", "filters": {}, "sort": "relevance"},
        member_signatures=signatures))
    base = SearchTree(database, output / "seed.sqlite3")
    for _ in range(3):
        base.save(str(uuid.uuid4()), snapshot.token, None, sessions)
    samples = {"baseline": [], "optimized": []}
    for iteration in range(args.rounds):
        variants = (("baseline", LegacyTree), ("optimized", SearchTree))
        for label, implementation in variants if iteration % 2 == 0 else reversed(variants):
            path = output / f"{label}-{iteration}.sqlite3"
            shutil.copyfile(base.path, path)
            tree = implementation(database, path)
            tree.list()
            budget_samples = []
            original_budget = tree._budget

            def measure_budget(connection, **kwargs):
                started = time.perf_counter()
                try:
                    return original_budget(connection, **kwargs)
                finally:
                    budget_samples.append((time.perf_counter() - started) * 1000)

            tree._budget = measure_budget
            identifier = str(uuid.uuid4())
            started = time.perf_counter()
            tree.save(identifier, snapshot.token, None, sessions)
            elapsed = (time.perf_counter() - started) * 1000
            print("budget", label, len(budget_samples), round(sum(budget_samples), 3), flush=True)
            recovered = tree.load(identifier, sessions)
            assert recovered.rows.tobytes() == snapshot.rows.tobytes()
            assert recovered.member_signatures == snapshot.member_signatures
            samples[label].append(elapsed)
            print(label, iteration, round(elapsed, 3), flush=True)
    report = {"boundary": "synthetic history save with three existing equal-sized snapshots; not search/UI latency",
              "rowsPerSnapshot": args.rows, "roundTripParity": True, "samplesMs": samples,
              "medianMs": {label: round(statistics.median(values), 3) for label, values in samples.items()}}
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(report["medianMs"])


if __name__ == "__main__":
    main()

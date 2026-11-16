import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import threading
import time

from sfx_model_kit.search_sessions import SearchSessions
from sfx_model_kit.search_tree import SearchTree


class SerializedTree(SearchTree):
    @contextmanager
    def _transaction(self, *, write=False):
        with self._lock():
            with super()._transaction(write=write) as connection:
                yield connection


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / ".cache"
    fixture, output = args.fixture.resolve(strict=True), args.output.resolve()
    if not fixture.is_relative_to(root) or not output.is_relative_to(root) or output.exists():
        raise ValueError("Use an existing isolated fixture and fresh project-cache output")
    output.mkdir()
    report = {"boundary": "isolated synthetic history with deliberately delayed commit, not production UI",
              "writerDelaySeconds": 3, "trials": []}
    for label, implementation in (("serialized", SerializedTree), ("concurrent", SearchTree)):
        path = output / f"{label}.sqlite3"
        with closing(sqlite3.connect((fixture / "seed.sqlite3").as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(path)) as target:
                source.backup(target)
        tree = implementation(fixture / "catalog.sqlite3", path)
        identifier = tree.list()["nodes"][0]["id"]
        sessions = SearchSessions()
        expected = tree.load(identifier, sessions)
        entered, release = threading.Event(), threading.Event()
        errors = []
        original = tree._commit

        def delayed_commit(connection):
            entered.set()
            if not release.wait(10):
                raise TimeoutError("Benchmark release missing")
            original(connection)

        def write():
            try:
                tree.update(identifier, scroll_top=123)
            except BaseException as error:
                errors.append(str(error))

        tree._commit = delayed_commit
        writer = threading.Thread(target=write)
        timer = threading.Timer(3, release.set)
        writer.start()
        try:
            assert entered.wait(5)
            timer.start()
            started = time.perf_counter()
            actual = tree.load(identifier, sessions)
            elapsed = (time.perf_counter() - started) * 1000
            assert actual.rows.tobytes() == expected.rows.tobytes()
            assert actual.member_signatures == expected.member_signatures
            report["trials"].append({"mode": label, "restoreMs": round(elapsed, 3), "rows": len(actual.rows),
                                     "writerStillWaiting": not release.is_set(), "parity": True})
            print(report["trials"][-1], flush=True)
        finally:
            release.set()
            timer.cancel()
            writer.join(10)
        assert not writer.is_alive() and not errors, errors
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import shutil
import statistics
import time

from benchmark_exact_hotpath import LegacyVectorCache
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.primary_eligibility_cache import PrimaryEligibilityCache
from sfx_model_kit.semantic_text_index import SemanticTextIndex


class LegacySelectionCache(PrimaryEligibilityCache):
    def _retain_selection(self, scope, token, requested, selected):
        pass


class LegacyTextIndex(SemanticTextIndex):
    def search(self, *args, **kwargs):
        self._published_proof = None
        return super().search(*args, **kwargs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    models = args.models.resolve(strict=True)
    if not output.is_relative_to(root / ".cache") or output.exists():
        raise ValueError("Use a fresh project cache directory")
    output.mkdir(parents=True)
    data = output / "data"
    data.mkdir()
    for name in ("app.sqlite3", "semantic-text-v1.sqlite3"):
        deadline = time.monotonic() + 120

        def progress(status, remaining, total):
            if time.monotonic() > deadline:
                raise TimeoutError("Read-only snapshot exceeded 120 seconds: " + name)

        with closing(sqlite3.connect((args.source / name).resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(data / name)) as target:
                target.execute("PRAGMA synchronous=OFF")
                source.backup(target, pages=4096, progress=progress)
        print("Copied", name, flush=True)
    with closing(sqlite3.connect(data / "semantic-text-v1.sqlite3")) as connection:
        connection.execute("UPDATE binding SET database_path=?", (str(data / "app.sqlite3"),))
        connection.commit()
    vectors = output / "vectors"
    vectors.mkdir()
    with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
        for position, (identifier, source_path) in enumerate(connection.execute("SELECT id,matrix_path FROM vector_generations WHERE state='active'").fetchall()):
            target = vectors / f"{position}.bin"
            shutil.copyfile(source_path, target)
            connection.execute("UPDATE vector_generations SET matrix_path=? WHERE id=?", (str(target), identifier))
        connection.commit()
    services = []
    report = {"boundary": "isolated warm backend search, same runtime, full-snapshot exact parity; not UI", "queries": {}}
    try:
        baseline = DesktopService(data, models)
        services.append(baseline)
        baseline.primary_eligibility_cache.close()
        baseline.primary_eligibility_cache = LegacySelectionCache(baseline.database, selection_max_rows=3_000_000, persist_selection=True)
        baseline.semantic_text_index.close()
        baseline.semantic_text_index = LegacyTextIndex(baseline.database, data / "semantic-text-v1.sqlite3", persist_validation=True)
        baseline.vector_cache = LegacyVectorCache()
        optimized = DesktopService(data, models)
        services.append(optimized)
        optimized.runtime = baseline.models()
        for query in ("armor", "sword", "heavy wooden door", "spider web shooting"):
            samples = {"baseline": [], "optimized": []}
            stages = {"baseline": [], "optimized": []}
            expected = None
            for iteration in range(4):
                pairs = (("baseline", baseline), ("optimized", optimized))
                for label, service in pairs if iteration % 2 == 0 else reversed(pairs):
                    started = time.perf_counter()
                    response = service.search(query)
                    elapsed = (time.perf_counter() - started) * 1000
                    rows = service.search_sessions.get(response["sessionId"]).rows.tobytes()
                    if expected is None:
                        expected = rows
                    assert rows == expected, "Full snapshot parity failure: " + query
                    if iteration:
                        samples[label].append(elapsed)
                        stages[label].append(response["performance"])
            report["queries"][query] = {"exactFullSnapshotParity": True, "samplesMs": samples, "traces": stages,
                                         "medianMs": {label: round(statistics.median(values), 3) for label, values in samples.items()}}
            print(query, report["queries"][query]["medianMs"], flush=True)
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    finally:
        for service in reversed(services):
            service.close()


if __name__ == "__main__":
    main()

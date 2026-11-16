import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import numpy as np

from sfx_model_kit.catalog_status import CatalogStatusCache
from sfx_model_kit.desktop_store import initialize


def main():
    project = Path(__file__).resolve().parents[1]
    database = project / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data/app.sqlite3"
    if not database.is_file() or not database.resolve().is_relative_to(project / ".cache"):
        raise ValueError("Expected the existing isolated QA catalog")
    initialize(database)
    cache = CatalogStatusCache()
    measurements = {}
    counts = None
    for mode in ("uncached", "cached"):
        samples = []
        statements = []
        for attempt in range(31):
            if mode == "uncached":
                cache.clear()
            started = time.perf_counter()
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
                connection.set_trace_callback(statements.append)
                connection.execute("BEGIN")
                result = cache.counts(connection)
            if counts is None:
                counts = result
            assert result == counts
            samples.append((time.perf_counter() - started) * 1000)
        measurements[mode] = {"firstMs": samples[0], "warmMedianMs": float(np.median(samples[1:])), "warmP95Ms": float(np.percentile(samples[1:], 95)), "samplesMs": samples,
                              "fullCountQueries": sum("count(" in statement.lower() for statement in statements)}
    assert measurements["uncached"]["fullCountQueries"] == 62
    assert measurements["cached"]["fullCountQueries"] == 0
    report = {"database": str(database), "counts": counts, "measurements": measurements, "scope": "Count cache only; QA schema migration permitted, subsequent reads mode=ro. No models, audio, desktop or full search latency measured."}
    output = project / "reports" / f"catalog-status-{datetime.now():%Y-%m-%d-%H%M%S}.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(output)
    print(json.dumps({"counts": counts, "measurements": {mode: {key: value for key, value in metrics.items() if key != "samplesMs"} for mode, metrics in measurements.items()}}))


if __name__ == "__main__":
    main()

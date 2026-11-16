import argparse
import json
from pathlib import Path
import statistics
import time

import numpy as np

from sfx_model_kit.vector_search import VectorSearchCache


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / ".cache"
    output = args.output.resolve()
    if not output.is_relative_to(root) or output.exists():
        raise ValueError("Use a fresh directory under the project cache")
    output.mkdir()
    generator = np.random.default_rng(77)
    path = output / "vectors.bin"
    with path.open("wb") as stream:
        for start in range(0, 1000000, 4096):
            rows = generator.standard_normal((min(4096, 1000000 - start), 512), dtype=np.float32)
            rows /= np.linalg.norm(rows, axis=1, keepdims=True)
            stream.write(rows.tobytes())
    matrix = np.memmap(path, mode="r", dtype="<f4", shape=(1000000, 512))
    query = generator.standard_normal(512, dtype=np.float32)
    query /= np.linalg.norm(query)
    report = {"boundary": "synthetic scoped-vector component only, excludes model, SQL, ranking and UI", "trials": []}
    for size in (238395, 500000, 1000000):
        selected = np.sort(generator.choice(size, size=2000, replace=False))
        scoped = matrix[:size]
        baseline_times, current_times = [], []
        for repeat in range(4):
            started = time.perf_counter()
            expected = (scoped @ query)[selected]
            baseline = (time.perf_counter() - started) * 1000
            started = time.perf_counter()
            actual = VectorSearchCache._scoped_scores(scoped, selected, query)
            current = (time.perf_counter() - started) * 1000
            np.testing.assert_allclose(actual, expected, atol=1e-6, rtol=1e-6)
            if repeat:
                baseline_times.append(baseline)
                current_times.append(current)
        trial = {"catalogRows": size, "selectedRows": len(selected),
                 "baselineMedianMs": statistics.median(baseline_times),
                 "currentMedianMs": statistics.median(current_times), "scoreTolerance": 1e-6}
        report["trials"].append(trial)
        print(trial, flush=True)
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()

import argparse
import json
from pathlib import Path
import statistics
import time

import numpy as np

from sfx_model_kit.vector_search import VectorSearchCache


def legacy(parts, limit, strict_scores=False):
    unique = {}
    for identifiers, scores in parts:
        for file_id, score in zip(identifiers.tolist(), scores.tolist()):
            unique[file_id] = max(unique.get(file_id, score if strict_scores else -1), score)
    return sorted(unique.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    output = args.report.resolve()
    if not output.is_relative_to(Path(__file__).resolve().parents[1] / '.cache') or output.exists():
        raise ValueError('Use a new report under the project cache')
    report = {'boundary': 'synthetic full-result vector merge only, no SQL/model/UI', 'trials': []}
    generator = np.random.default_rng(942)
    for size in (238142, 500000, 1000000):
        identifiers = generator.permutation(np.arange(1, size + 1, dtype=np.int64))
        scores = generator.uniform(-1, 1, size).astype(np.float32)
        parts = [(identifiers[start:start + 8192], scores[start:start + 8192]) for start in range(0, size, 8192)]
        expected = legacy(parts, size)
        timings = {'baseline': [], 'optimized': []}
        for repeat in range(4):
            variants = [('baseline', legacy), ('optimized', VectorSearchCache._merge_scores)]
            for name, action in variants if repeat % 2 == 0 else reversed(variants):
                started = time.perf_counter()
                actual = action(parts, size, False)
                elapsed = (time.perf_counter() - started) * 1000
                assert actual == expected
                if repeat:
                    timings[name].append(elapsed)
        trial = {'rows': size, 'exactParity': True, 'samplesMs': timings,
                 'medianMs': {name: statistics.median(values) for name, values in timings.items()}}
        report['trials'].append(trial)
        print(trial, flush=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()

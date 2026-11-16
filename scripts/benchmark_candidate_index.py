"""Offline candidate-index benchmark; never integrates or enables production ANN.

Run with the project's dev Python and PYTHONPATH pointing at src and the optional
isolated USearch runtime. No packages are installed. Default input is synthetic.
Real inputs are float32 .npy matrices, optionally with original row indices in a
one-dimensional integer .npy file. --eligible-rows declares ground-truth scope;
without it ALL matrix rows are eligible, even if --rows indexes only a subset.
--representative requires an independently reviewed --representative-binding
JSON matching RepresentativeBinding's fields. This script never creates one or
promotes an existing query set. Candidate recall does not prove representative
coverage. Use --requested-depth 2000 --candidate-count 3000 for depth evaluation.
Artifacts default to a temporary directory; --output-dir must not already exist.
"""

import argparse
import json
from pathlib import Path
import tempfile
from time import perf_counter

import numpy as np

from sfx_model_kit.candidate_index import (
    CandidateIndex, CandidateUnavailable, GenerationIdentity, Limits, RepresentativeBinding,
)


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vectors', type=Path)
    parser.add_argument('--queries', type=Path)
    parser.add_argument('--rows', type=Path)
    parser.add_argument('--eligible-rows', type=Path)
    parser.add_argument('--delta-rows', type=Path)
    parser.add_argument('--model-id')
    parser.add_argument('--generation-id')
    parser.add_argument('--query-set-id')
    parser.add_argument('--representative', action='store_true')
    parser.add_argument('--representative-binding', type=Path)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--synthetic-rows', type=int, default=2000)
    parser.add_argument('--dimension', type=int, default=64)
    parser.add_argument('--query-count', type=int, default=20)
    parser.add_argument('--seed', type=int, default=91)
    parser.add_argument('--candidate-count', type=int, default=256)
    parser.add_argument('--requested-depth', type=int, default=100)
    parser.add_argument('--batch-rows', type=int, default=4096)
    args = parser.parse_args()
    if args.vectors is None:
        if any((args.queries, args.rows, args.eligible_rows, args.delta_rows,
                args.representative, args.representative_binding, args.model_id,
                args.generation_id, args.query_set_id)):
            parser.error('synthetic mode cannot carry real identity or representative claims')
        if args.synthetic_rows < 100 or args.dimension < 1 or args.query_count < 1:
            parser.error('synthetic mode requires >=100 rows, positive dimension and query count')
    elif not all((args.queries, args.model_id, args.generation_id, args.query_set_id)):
        parser.error('real inputs require queries, model-id, generation-id and query-set-id')
    if bool(args.representative_binding) != args.representative:
        parser.error('--representative requires --representative-binding and vice versa')
    if not 100 <= args.candidate_count <= 4096 or args.batch_rows < 1:
        parser.error('candidate-count must be 100..4096 and batch-rows must be positive')
    if not 1 <= args.requested_depth <= args.candidate_count:
        parser.error('requested-depth must be positive and no greater than candidate-count')
    return args


def _benchmark(args, artifact_path):
    synthetic = args.vectors is None
    if synthetic:
        generator = np.random.default_rng(args.seed)
        vectors = generator.normal(size=(args.synthetic_rows, args.dimension)).astype(np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        queries = generator.normal(size=(args.query_count, args.dimension)).astype(np.float32)
        queries /= np.linalg.norm(queries, axis=1, keepdims=True)
        model_id = 'synthetic-normalized-f32'
        generation_id = f'synthetic-seed-{args.seed}'
        query_set_id = f'synthetic-independent-seed-{args.seed}'
    else:
        vectors = np.load(args.vectors, mmap_mode='r', allow_pickle=False)
        queries = np.load(args.queries, mmap_mode='r', allow_pickle=False)
        model_id, generation_id, query_set_id = args.model_id, args.generation_id, args.query_set_id
    rows = np.arange(len(vectors), dtype=np.int64) if args.rows is None else np.load(args.rows, allow_pickle=False)
    eligible = (np.arange(len(vectors), dtype=np.int64) if args.eligible_rows is None
                else np.load(args.eligible_rows, allow_pickle=False))
    delta = np.empty(0, dtype=np.int64) if args.delta_rows is None else np.load(args.delta_rows, allow_pickle=False)
    binding = None
    if args.representative_binding:
        if args.representative_binding.stat().st_size > 65536:
            raise ValueError('oversized representative binding')
        binding = RepresentativeBinding.from_dict(json.loads(args.representative_binding.read_text(encoding='utf-8')))
    started = perf_counter()
    identity = GenerationIdentity.from_vectors(model_id, generation_id, vectors)
    identity_seconds = perf_counter() - started
    limits = Limits(batch_rows=args.batch_rows)
    started = perf_counter()
    index = CandidateIndex.build(artifact_path, identity, vectors, rows, limits=limits)
    build_seconds = perf_counter() - started
    started = perf_counter()
    index = CandidateIndex.open(artifact_path, identity, vectors, limits=limits)
    open_seconds = perf_counter() - started
    started = perf_counter()
    quality = index.measure_quality(queries, query_set_id=query_set_id,
                                    representative=args.representative, representative_binding=binding,
                                    candidate_count=args.candidate_count, requested_depth=args.requested_depth,
                                    eligible_rows=eligible, delta_rows=delta)
    evaluation_seconds = perf_counter() - started
    candidate_times, exact_times, candidate_counts = [], [], []
    for query in queries:
        started = perf_counter()
        candidates = index._candidates(query, args.candidate_count, lambda: None)
        candidates = np.union1d(candidates, delta)
        index._exact(query, candidates, args.requested_depth, lambda: None)
        candidate_times.append(perf_counter() - started)
        candidate_counts.append(len(candidates))
        started = perf_counter()
        index._exact(query, np.sort(eligible), args.requested_depth, lambda: None)
        exact_times.append(perf_counter() - started)
    gated = index.search(queries[0], enabled=True, candidate_count=args.candidate_count,
                         limit=args.requested_depth, eligible_rows=eligible, delta_rows=delta,
                         representative_binding=binding)
    return dict(synthetic=synthetic, production_proven=False, usable=gated.available,
                gate_reason=gated.reason, ann_enabled_by_default=False, full_total=None,
                indexed_base_rows=len(rows), candidate_counts=candidate_counts,
                quality=quality, identity_seconds=identity_seconds, build_seconds=build_seconds,
                open_seconds=open_seconds, evaluation_seconds=evaluation_seconds,
                candidate_rerank_ms_p50=float(np.median(candidate_times) * 1000),
                candidate_rerank_ms_p95=float(np.percentile(candidate_times, 95) * 1000),
                exact_eligible_ms_p50=float(np.median(exact_times) * 1000),
                timing_scope='warm vector-only; excludes model inference, translation, UI and production integration',
                artifact_path=str(artifact_path) if args.output_dir else None)


def main():
    args = _arguments()
    try:
        if args.output_dir:
            result = _benchmark(args, args.output_dir)
        else:
            with tempfile.TemporaryDirectory(prefix='candidate-benchmark-') as directory:
                result = _benchmark(args, Path(directory) / 'artifact')
    except (CandidateUnavailable, ValueError, OSError) as error:
        print(json.dumps(dict(available=False, reason=str(error), production_proven=False)))
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

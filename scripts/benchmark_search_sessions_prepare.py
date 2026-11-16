"""Synthetic prepare-only benchmark; no service, models, or production catalog."""

import argparse
import gc
import json
import statistics
import time
import tracemalloc

import numpy as np

from sfx_model_kit.search_sessions import ROW_TYPE, SearchSessions


def original_prepare(sessions, ranked, keyword, semantic, metadata, **private):
    with sessions.lock:
        if len(ranked) > sessions.max_rows:
            raise ValueError("Snapshot capacity exceeded")
    rows = np.empty(len(ranked), dtype=ROW_TYPE)
    rows["id"] = [identifier for identifier, score in ranked]
    rows["score"] = [np.nan if score is None else score for identifier, score in ranked]
    rows["keyword"] = [keyword.get(identifier, np.nan) for identifier, score in ranked]
    rows["semantic"] = [semantic.get(identifier, np.nan) for identifier, score in ranked]
    return sessions.prepare_rows(rows, metadata, **private)


def original_column_times(ranked, keyword, semantic):
    rows = np.empty(len(ranked), dtype=ROW_TYPE)
    timings = {}
    started = time.perf_counter()
    rows["id"] = [identifier for identifier, score in ranked]
    timings["id"] = time.perf_counter() - started
    started = time.perf_counter()
    rows["score"] = [np.nan if score is None else score for identifier, score in ranked]
    timings["score"] = time.perf_counter() - started
    started = time.perf_counter()
    rows["keyword"] = [keyword.get(identifier, np.nan) for identifier, score in ranked]
    timings["keyword"] = time.perf_counter() - started
    started = time.perf_counter()
    rows["semantic"] = [semantic.get(identifier, np.nan) for identifier, score in ranked]
    timings["semantic"] = time.perf_counter() - started
    return timings


def benchmark(size, repeats):
    rng = np.random.default_rng(20260922)
    identifiers = rng.permutation(size).tolist()
    ranked = list(zip(identifiers, np.sort(rng.uniform(-1, 1, size))[::-1].tolist()))
    keyword = dict(zip(identifiers[:2000], rng.random(min(size, 2000)).tolist()))
    semantic = dict(ranked)
    sessions = SearchSessions()
    private = {"executed_options": {"mode": "hybrid", "filters": {}}, "member_signatures": b"x" * (32 * size)}
    metadata = {"retrieval": {"candidateCount": size, "acceptedCount": size}, "query": "fixture"}
    actions = {
        "original": lambda: original_prepare(sessions, ranked, keyword, semantic, metadata, **private),
        "current": lambda: sessions.prepare(ranked, keyword, semantic, metadata, **private),
    }
    expected = actions["original"]()
    actual = actions["current"]()
    assert actual.rows.tobytes() == expected.rows.tobytes()
    assert actual.metadata == expected.metadata and actual.executed_options == expected.executed_options
    assert not actual.rows.flags.writeable
    del expected, actual
    samples = {name: [] for name in actions}
    for repetition in range(repeats):
        for name in (tuple(actions) if repetition % 2 == 0 else tuple(reversed(actions))):
            gc.collect()
            started = time.perf_counter()
            snapshot = actions[name]()
            samples[name].append(time.perf_counter() - started)
            del snapshot
    peaks = {}
    for name, action in actions.items():
        gc.collect()
        tracemalloc.start()
        snapshot = action()
        peaks[name] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        del snapshot
    medians = {name: statistics.median(values) for name, values in samples.items()}
    columns = [original_column_times(ranked, keyword, semantic) for repetition in range(repeats)]
    return {"rows": size, "seconds": medians, "speedup": medians["original"] / medians["current"],
            "original_column_seconds": {name: statistics.median(sample[name] for sample in columns) for name in columns[0]},
            "peak_traced_bytes": peaks, "repeats": repeats,
            "boundary": "prepare only; excludes signatures, scoring, database, service and UI"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[238000, 1000000])
    parser.add_argument("--repeats", type=int, default=5)
    arguments = parser.parse_args()
    if arguments.repeats < 1 or any(not 0 <= size <= 2000000 for size in arguments.sizes):
        parser.error("Use positive repeats and sizes within snapshot capacity")
    for size in arguments.sizes:
        print(json.dumps(benchmark(size, arguments.repeats)), flush=True)

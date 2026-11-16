"""Opt-in isolated DesktopService benchmark; default invocation prints a plan."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlparse
from urllib.request import url2pathname

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
CACHE = PROJECT / ".cache"
SOURCE = CACHE / "exact-hotpath-20260922/service-trial2/data"
VECTOR_SOURCE = CACHE / "scoped-vectors-scale-20260922/vectors.bin"
DATABASES = ("app.sqlite3", "semantic-text-v1.sqlite3")
BOUNDARY = (
    "Sequential complete DesktopService.search, not worker/IPC/UI latency. Real scope, "
    "lexical index, vector search, fusion, policy, sorting, identity capture, full snapshot, "
    "history admission and first-page hydration remain enabled. Model loading/inference "
    "and translation inference are excluded: ASCII queries use supplied or deterministic "
    "synthetic precomputed query vectors. Cold means a fresh child process/service and "
    "empty application restart-cache directory, with prebuilt lexical index; NOT cold OS "
    "pages or cold models. OS cache and competing load are uncontrolled. Warm calls rerun "
    "the actual search, never session paging. Setup, parity, history drain, service close "
    "and JSON serialization are outside searchWallMs and reported separately. History "
    "projection may overlap search and is drained between calls. Synthetic catalogs use "
    "two disjoint generation mappings over ONE shared read-only 1M-row matrix: mapped "
    "catalog size is not physical matrix size. No source audio or production service is used."
)


def legacy_merge(parts, limit, strict_scores):
    from sfx_model_kit.request_context import checkpoint
    merged = {}
    for identifiers, scores in parts:
        checkpoint()
        for identifier, score in zip(identifiers.tolist(), scores.tolist()):
            merged[identifier] = max(merged.get(identifier, score if strict_scores else -1), score)
    return sorted(merged.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


def parse_sizes(values):
    aliases = {"current": "current", "238k": "current", "238395": "current",
               "500k": 500000, "500000": 500000, "1m": 1000000, "1000000": 1000000}
    try:
        return list(dict.fromkeys(aliases[value.lower()] for value in values))
    except KeyError as error:
        raise ValueError("Allowed sizes: current, 500k, 1m") from error


def ordinary_path(path, *, transient=False):
    path = Path(os.path.abspath(path))
    if transient:
        ordinary_path(path.parent)
    elif path.resolve() != path:
        raise ValueError(f"Redirected path is forbidden: {path}")
    try:
        observed = path.lstat() if transient else path.stat()
    except FileNotFoundError:
        return path
    if transient and (stat.S_ISLNK(observed.st_mode) or getattr(observed, 'st_file_attributes', 0) & 1024):
        raise ValueError(f"Redirected sidecar is forbidden: {path}")
    if stat.S_ISREG(observed.st_mode) and observed.st_nlink != 1:
        raise ValueError(f"Hard-linked file is forbidden: {path}")
    return path


def validate_output(path, fresh=True):
    output = ordinary_path(path)
    if (not output.is_relative_to(CACHE) or output == CACHE or (fresh and output.exists())
            or output.is_relative_to(SOURCE.parent) or output.is_relative_to(VECTOR_SOURCE.parent)
            or SOURCE.is_relative_to(output) or VECTOR_SOURCE.is_relative_to(output)):
        raise ValueError("Use a fresh output directory inside project .cache, outside input fixtures")
    return output


def file_stamp(path):
    path = ordinary_path(path)
    info = path.stat()
    return {"path": str(path), "bytes": info.st_size, "mtimeNs": info.st_mtime_ns,
            "device": info.st_dev, "inode": info.st_ino}


def source_hashes():
    paths = sorted((PROJECT / "src/sfx_model_kit").glob("*.py"))
    paths += sorted((PROJECT / "src/sfx_model_kit").glob("*.sql"))
    paths.append(Path(__file__))
    return {str(path.relative_to(PROJECT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def require_snapshot_parity(expected, actual):
    if expected != actual:
        raise AssertionError("Full snapshot .rows.tobytes() mismatch: IDs, order or score bits changed")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False), encoding="utf8")


def backup_sqlite(source, target):
    source, target = ordinary_path(source), ordinary_path(target)
    if not source.is_file() or target.exists() or source == target:
        raise ValueError("Backup requires an existing source and a new independent target")
    for suffix in ("-wal", "-shm", "-journal"):
        ordinary_path(Path(str(source) + suffix), transient=True)
    deadline = time.monotonic() + 300

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError(f"SQLite backup deadline exceeded: {source}")

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(target)) as writer:
            reader.backup(writer, pages=4096, progress=progress)


def clone_catalog(source, target):
    target.mkdir(parents=True)
    for name in DATABASES:
        backup_sqlite(source / name, target / name)
    with closing(sqlite3.connect(target / DATABASES[1])) as connection:
        connection.execute("UPDATE binding SET database_path=?", (str(target / DATABASES[0]),))
        connection.commit()


def catalog_inventory(data):
    database = ordinary_path(data / "app.sqlite3")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        rows = connection.execute("SELECT count(*) FROM audio_files").fetchone()[0]
        available = connection.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0]
        generations = connection.execute(
            "SELECT id,matrix_path,row_count FROM vector_generations WHERE state='active' ORDER BY id").fetchall()
    vectors = []
    for identifier, value, row_count in generations:
        path = ordinary_path(value)
        if not path.is_relative_to(SOURCE.parent / "vectors"):
            raise ValueError(f"Current catalog references a vector outside isolated trial2/vectors: {path}")
        stamp = file_stamp(path)
        if stamp["bytes"] != row_count * 512 * 4:
            raise ValueError(f"Invalid matrix size: {path}")
        vectors.append({"generation": identifier, "rows": row_count, **stamp})
    return {"rows": rows, "available": available, "vectors": vectors}


def build_synthetic(data, size, vector_path):
    from sfx_model_kit.desktop_store import SPACE, DIMENSION
    from sfx_model_kit.semantic_text_index import SemanticTextIndex
    data.mkdir(parents=True)
    database = data / "app.sqlite3"
    physical_rows, remainder = divmod(vector_path.stat().st_size, DIMENSION * 4)
    if remainder or not 0 < size <= physical_rows:
        raise ValueError("Synthetic mappings must fit the existing matrix")
    timestamp = "2026-09-22T00:00:00Z"
    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript((PROJECT / "src/sfx_model_kit" / name).read_text(encoding="utf8"))
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("INSERT INTO libraries(id,name,root_path,file_count,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                           ("synthetic", "synthetic metadata only", str(data / "no-source-audio"), size, timestamp, timestamp))
        for generation in ("scale-0", "scale-1"):
            connection.execute(
                "INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at,activated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (generation, "synthetic", SPACE, DIMENSION, "active", physical_rows, str(vector_path), "", timestamp, timestamp))
        connection.commit()
        vocabulary = ("armor", "sword", "heavy wooden door", "spider web shooting", "wind", "water")
        for start in range(0, size, 2048):
            records, details, mappings, lexical = [], [], [], []
            for position in range(start, min(start + 2048, size)):
                identifier = position + 1
                term = vocabulary[position % len(vocabulary)]
                stem = f"{term} {identifier:07}"
                name = stem + ".wav"
                path = str(data / "no-source-audio" / name)
                records.append((identifier, "synthetic", path, name, stem, "wav", str(data / "no-source-audio"), 64, 1, timestamp))
                details.append((identifier, 1000 + position % 10000, 48000, 2, term, term))
                mappings.append((f"scale-{position % 2}", position, identifier))
                lexical.append((identifier, name, term, term, "", path))
            with connection:
                connection.executemany("INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", records)
                connection.executemany("INSERT INTO audio_details(file_id,duration_ms,sample_rate,channels,description,keywords) VALUES(?,?,?,?,?,?)", details)
                connection.executemany("INSERT INTO vector_rows(generation_id,row_index,file_id) VALUES(?,?,?)", mappings)
                connection.executemany("INSERT INTO detail_fts(rowid,file_name,description,keywords,category,path) VALUES(?,?,?,?,?,?)", lexical)
        index = SemanticTextIndex(database, data / "semantic-text-v1.sqlite3")
        try:
            connection.execute("BEGIN")
            index.search(connection, '"benchmark_prebuild_absent"')
            connection.rollback()
        finally:
            index.close()
    return {"catalogRows": size, "physicalVectorRows": physical_rows, "generations": 2,
            "layout": "disjoint alternating mappings sharing the same full matrix; no vector copy"}


@contextmanager
def isolated_sqlite(data):
    original = sqlite3.connect

    def guarded(target, *args, **kwargs):
        value = os.fspath(target)
        if value != ":memory:":
            path = Path(url2pathname(urlparse(value).path)) if value.startswith("file:") else Path(value)
            path = ordinary_path(path)
            if not path.is_relative_to(data):
                raise ValueError(f"Service tried to open a database outside its private profile: {path}")
            for suffix in ("-wal", "-shm", "-journal"):
                ordinary_path(Path(str(path) + suffix), transient=True)
        connection = original(target, *args, **kwargs)
        connection.set_authorizer(lambda action, *unused: sqlite3.SQLITE_DENY
                                 if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK)
        return connection

    with patch.object(sqlite3, "connect", guarded):
        yield


def run_worker(config_path):
    config_path = ordinary_path(config_path)
    if not config_path.is_relative_to(CACHE):
        raise ValueError("Worker configuration must be inside project cache")
    config = json.loads(config_path.read_text(encoding="utf8"))
    output, data = ordinary_path(config["output"]), ordinary_path(config["data"])
    if (not output.is_relative_to(CACHE) or output == CACHE
            or output.is_relative_to(SOURCE.parent) or output.is_relative_to(VECTOR_SOURCE.parent)
            or not data.is_relative_to(output) or not config_path.is_relative_to(output)):
        raise ValueError("Invalid isolated worker paths")
    for key in ("expected", "result"):
        if not ordinary_path(config[key]).is_relative_to(output):
            raise ValueError("Worker artifacts must stay inside output")
    if not config.get("fusionReady") or source_hashes() != config["sourceHashes"]:
        raise ValueError("Fusion readiness missing or source changed after planning")
    imported = time.perf_counter()
    import numpy as np
    from sfx_model_kit import desktop_service, native_rank, native_rank_accelerated
    import_ms = (time.perf_counter() - imported) * 1000
    embedding = np.asarray(config["embedding"], dtype=np.float32).reshape(1, 512)

    class PrecomputedRuntime:
        def embed_text(self, text):
            if text != config["query"]:
                raise ValueError("Unexpected encoder request; inference is excluded")
            return embedding.copy()

    result = {"variant": config["variant"], "query": config["query"], "coldRound": config["coldRound"],
              "importMs": import_ms, "numpy": np.__version__, "samples": []}
    with isolated_sqlite(data):
        started = time.perf_counter()
        service = desktop_service.DesktopService(data, data / "models-not-used")
        result["serviceInitMs"] = (time.perf_counter() - started) * 1000
        service.runtime = PrecomputedRuntime()
        original_merge = service.vector_cache._merge_scores
        merge_calls = 0
        fusion_calls = 0

        def merge(parts, limit, strict_scores):
            nonlocal merge_calls
            merge_calls += 1
            function = legacy_merge if config["variant"] == "baseline" else original_merge
            return function(parts, limit, strict_scores)

        def fusion(semantic, text):
            nonlocal fusion_calls
            fusion_calls += 1
            function = native_rank.fuse_rankings if config["variant"] == "baseline" else native_rank_accelerated.fuse_rankings
            return function(semantic, text)

        service.vector_cache._merge_scores = merge
        try:
            for iteration in range(config["rounds"] + 1):
                before_merge, before_fusion = merge_calls, fusion_calls
                with patch.object(desktop_service, "fuse_rankings", fusion):
                    started = time.perf_counter()
                    response = service.search(query=config["query"], mode="hybrid", limit=200,
                                              sort="relevance", personalization_mode="neutral",
                                              **({"progress_id": f"benchmark-{iteration}"} if config.get("progressive") else {}))
                    search_ms = (time.perf_counter() - started) * 1000
                started = time.perf_counter()
                encoded = json.dumps(response, ensure_ascii=True, allow_nan=False)
                serialization_ms = (time.perf_counter() - started) * 1000
                if config.get("progressive"):
                    progress = service.search_progress(f"benchmark-{iteration}")
                    if progress['state'] != 'complete' or progress['results'] or progress['revision'] < 2:
                        raise AssertionError('Progressive first page was not published and cleaned up')
                started = time.perf_counter()
                snapshot = service.search_sessions.get(response["sessionId"])
                rows = snapshot.rows.tobytes()
                expected_path = Path(config["expected"])
                if not expected_path.exists():
                    if config["variant"] != "baseline":
                        raise AssertionError("Baseline oracle must publish the first reference snapshot")
                    expected_path.write_bytes(rows)
                require_snapshot_parity(expected_path.read_bytes(), rows)
                if response["total"] != len(snapshot.rows) or response.get("totalIsExact") is not True:
                    raise AssertionError("Complete snapshot total is inconsistent")
                if (len(response["results"]) != min(200, len(snapshot.rows))
                        or response["hasMore"] != (len(snapshot.rows) > 200)
                        or [record["id"] for record in response["results"]] != snapshot.rows["id"][:200].tolist()):
                    raise AssertionError("First page differs from complete snapshot")
                if fusion_calls == before_fusion or response.get("warning"):
                    raise AssertionError("Fusion hook was not exercised or semantic fallback occurred")
                if config["synthetic"] and merge_calls == before_merge:
                    raise AssertionError("Synthetic trial did not exercise the coordinated merge hook")
                trace = response.get("performance")
                if not trace or trace.get("status") != "ok" or not trace.get("stagesMs"):
                    raise AssertionError("Actual service stage instrumentation is missing")
                proof_ms = (time.perf_counter() - started) * 1000
                started = time.perf_counter()
                history = service.history.flush(timeout=10)
                drain_ms = (time.perf_counter() - started) * 1000
                sample = {"temperature": "cold" if iteration == 0 else "warm", "iteration": iteration,
                          "searchWallMs": search_ms, "serializationMs": serialization_ms,
                          "responseBytes": len(encoded.encode("utf8")), "parityMs": proof_ms,
                          "snapshotRows": len(snapshot.rows), "snapshotBytes": len(rows),
                          "snapshotSha256": hashlib.sha256(rows).hexdigest(), "exactFullSnapshotParity": True,
                          "mergeCalls": merge_calls - before_merge, "fusionCalls": fusion_calls - before_fusion,
                          "performance": trace, "historyDrainMs": drain_ms, "history": history}
                result["samples"].append(sample)
                write_json(Path(config["result"]), result)
                if not history["drained"]:
                    raise AssertionError("Fixture history did not drain; no clean following sample")
        finally:
            started = time.perf_counter()
            service.close()
            result["serviceCloseMs"] = (time.perf_counter() - started) * 1000
            write_json(Path(config["result"]), result)
    if source_hashes() != config["sourceHashes"]:
        raise AssertionError("Source changed during worker execution")


def embeddings_for(queries, source):
    import numpy as np
    if source:
        source = ordinary_path(source)
        if source.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Embedding archive must be at most 4 MiB")
        with np.load(source, allow_pickle=False) as archive:
            values = {query: np.asarray(archive[query], dtype=np.float32).reshape(512) for query in queries}
        provenance = {"kind": "provided npz keyed by exact query", "path": str(source),
                      "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    else:
        values = {}
        for query in queries:
            seed = int.from_bytes(hashlib.sha256(query.encode("ascii")).digest()[:8], "little")
            vector = np.random.default_rng(seed).standard_normal(512).astype(np.float32)
            values[query] = vector / np.linalg.norm(vector)
        provenance = {"kind": "deterministic synthetic query vectors, NOT CLAP text embeddings; no relevance claim"}
    for query, vector in values.items():
        if not np.isfinite(vector).all() or not .99 <= np.linalg.norm(vector) <= 1.01:
            raise ValueError(f"Expected finite unit-normalized 512D embedding: {query}")
    return {query: vector.tolist() for query, vector in values.items()}, provenance


def summarize(trials):
    summary = {}
    for trial in trials:
        for sample in trial["samples"]:
            key = f'{trial["size"]}/{trial["query"]}/{trial["variant"]}/{sample["temperature"]}'
            summary.setdefault(key, []).append(sample)
    return {key: {"samples": len(samples),
                  "medianSearchWallMs": statistics.median(sample["searchWallMs"] for sample in samples),
                  "medianStagesMs": {stage: statistics.median(sample["performance"]["stagesMs"].get(stage, 0) for sample in samples)
                                     for stage in sorted(set().union(*(sample["performance"]["stagesMs"] for sample in samples)))}}
            for key, samples in summary.items()}


def resolve_measurement_options(args, previous):
    if previous:
        args.sizes = [str(size) for size in previous["sizes"]]
    defaults = previous or {"queries": ["armor", "sword", "heavy wooden door", "spider web shooting"],
                            "rounds": 3, "coldRounds": 1}
    for attribute, key in (("queries", "queries"), ("rounds", "rounds"), ("cold_rounds", "coldRounds")):
        if getattr(args, attribute) is None:
            setattr(args, attribute, defaults[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=CACHE / ("scalable-service-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    parser.add_argument("--sizes", nargs="+", default=["current"], help="current (238k), 500k, 1m; only selected fixtures are prepared")
    parser.add_argument("--queries", nargs="+")
    parser.add_argument("--rounds", type=int, help="warm repeats per fresh process (default 3, or prepared value on resume)")
    parser.add_argument("--cold-rounds", type=int, help="fresh processes per variant (default 1, or prepared value on resume)")
    parser.add_argument("--embeddings", type=Path, help="optional npz: exact ASCII query keys -> normalized 512D vectors")
    parser.add_argument("--timeout", type=int, default=900, help="seconds allowed per worker")
    parser.add_argument("--run", action="store_true", help="prepare copied profiles and execute workers; otherwise read-only plan")
    parser.add_argument("--prepare-only", action="store_true", help="prepare selected private SQLite profiles without timing any service searches")
    parser.add_argument("--resume", action="store_true", help="with --run, reuse untouched prepared fixtures; explicit queries/rounds/embeddings override saved measurement settings")
    parser.add_argument("--fusion-ready", action="store_true", help="explicit coordination acknowledgment required with --run")
    parser.add_argument("--self-test", action="store_true", help="safety tests and a tiny isolated 16-row service parity smoke test")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.self_test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(BenchmarkContractTests)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    if args.worker:
        run_worker(args.worker)
        return 0
    if args.run and not args.fusion_ready:
        parser.error("--run requires --fusion-ready after coordination; nothing has been created")
    if args.prepare_only and (args.run or args.resume) or args.resume and not args.run:
        parser.error("Use --prepare-only alone, or --resume --run --fusion-ready")
    previous = None
    if args.resume:
        prepared_output = validate_output(args.output, fresh=False)
        previous = json.loads(ordinary_path(prepared_output / "report.json").read_text(encoding="utf8"))
        if (previous.get("version") != 1 or previous.get("status") != "prepared" or previous.get("trials")
                or previous.get("output") != str(prepared_output)):
            raise ValueError("Resume requires this script's untouched prepared manifest; completed or partial timings are not overwritten")
    resolve_measurement_options(args, previous)
    sizes = parse_sizes(args.sizes)
    output = validate_output(args.output, fresh=not args.resume)
    if not 1 <= args.rounds <= 20 or not 1 <= args.cold_rounds <= 10 or args.timeout < 1:
        parser.error("rounds must be 1..20, cold-rounds 1..10, timeout positive")
    queries = list(dict.fromkeys(args.queries))
    if not queries or any(not query.strip() or not query.isascii() or len(query) > 1024 for query in queries):
        parser.error("Use nonempty ASCII queries up to 1024 characters; translation inference is excluded")
    inventory = catalog_inventory(SOURCE) if "current" in sizes else None
    stamps = {item["path"]: file_stamp(Path(item["path"])) for item in inventory["vectors"]} if inventory else {}
    if any(size != "current" for size in sizes):
        vector_stamp = file_stamp(VECTOR_SOURCE)
        if vector_stamp["bytes"] != 1000000 * 512 * 4:
            raise ValueError("Expected the existing 1M x 512 float32 vector fixture; will not regenerate it")
        stamps[str(VECTOR_SOURCE)] = vector_stamp
    report = {"version": 1, "status": "planned", "boundary": BOUNDARY,
              "output": str(output), "source": str(SOURCE), "sizes": sizes, "currentInventory": inventory,
              "queries": queries, "rounds": args.rounds, "coldRounds": args.cold_rounds,
              "vectorStamps": stamps, "vectorProof": "size/mtime/device/inode drift checks, not whole-file cryptographic proof",
              "baseline": "current DesktopService with instance legacy dict vector merge and native_rank oracle fusion",
              "optimized": "same DesktopService with current vector merge and native_rank_accelerated fusion",
              "baselineLimit": "isolates merge/fusion only; NOT the entire historical v11 package",
              "resultPolicy": "existing complete default only; no new RPC fields and no top-K truncation",
              "diskPlan": "two independent SQLite profiles per selected size; one synthetic catalog build per size; zero vector copies; preserve artifacts",
              "workerCount": len(sizes) * len(queries) * args.cold_rounds * 2,
              "sourceHashes": source_hashes(), "platform": platform.platform(), "python": sys.version,
              "threadEnvironment": {key: os.environ.get(key) for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
              "trials": []}
    if not args.run and not args.prepare_only:
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return 0
    if previous:
        if previous["vectorStamps"] != stamps:
            raise ValueError("Shared vectors changed since fixture preparation")
        embeddings = previous["queryEmbeddings"]
        report.update(embeddingProvenance=previous["embeddingProvenance"], fixtures=previous["fixtures"],
                      preparedSourceHashes=previous["sourceHashes"])
        if args.embeddings:
            embeddings, report["embeddingProvenance"] = embeddings_for(queries, args.embeddings)
        elif any(query not in embeddings for query in queries):
            raise ValueError("New resume queries require --embeddings; saved vectors do not cover every query")
        embeddings = {query: embeddings[query] for query in queries}
        for size in sizes:
            for variant in ("baseline", "optimized"):
                for name in DATABASES:
                    if not ordinary_path(output / str(size) / variant / "data" / name).is_file():
                        raise ValueError("Prepared catalog missing")
    else:
        embeddings, report["embeddingProvenance"] = embeddings_for(queries, args.embeddings)
        output.mkdir(parents=True)
    report["queryEmbeddings"] = embeddings
    report_path = output / "report.json"
    report["status"] = "preparing" if args.prepare_only else "running"
    write_json(report_path, report)
    try:
        for size in sizes:
            group = output / str(size)
            baseline_data, optimized_data = group / "baseline/data", group / "optimized/data"
            if not previous:
                print("Preparing", size, "SQLite profiles; shared vectors are read-only", flush=True)
                started = time.perf_counter()
                if size == "current":
                    clone_catalog(SOURCE, baseline_data)
                    layout = inventory
                else:
                    layout = build_synthetic(baseline_data, size, VECTOR_SOURCE)
                clone_catalog(baseline_data, optimized_data)
                report.setdefault("fixtures", {})[str(size)] = {"setupMs": (time.perf_counter() - started) * 1000, "layout": layout}
                write_json(report_path, report)
            if args.prepare_only:
                continue
            for query_index, query in enumerate(queries):
                expected = group / f"query-{query_index}-oracle.rows.bin"
                for cold_round in range(args.cold_rounds):
                    variants = ("baseline", "optimized") if cold_round % 2 == 0 else ("optimized", "baseline")
                    for variant in variants:
                        if source_hashes() != report["sourceHashes"]:
                            raise AssertionError("Source changed while benchmark was active")
                        if any(file_stamp(Path(path)) != stamp for path, stamp in stamps.items()):
                            raise AssertionError("Shared vector fixture changed")
                        data = baseline_data if variant == "baseline" else optimized_data
                        name = f"query-{query_index}-cold-{cold_round}-{variant}"
                        if (data / "cache").exists():
                            (data / "cache").rename(data.parent / (name + "-previous-cache"))
                        config_path, result_path = group / (name + ".config.json"), group / (name + ".result.json")
                        config = {"output": str(output), "data": str(data), "query": query, "variant": variant,
                                  "rounds": args.rounds, "coldRound": cold_round, "expected": str(expected),
                                  "result": str(result_path), "synthetic": size != "current", "embedding": embeddings[query],
                                  "fusionReady": True, "sourceHashes": report["sourceHashes"]}
                        write_json(config_path, config)
                        started = time.perf_counter()
                        with (group / (name + ".log")).open("w", encoding="utf8") as log:
                            subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(config_path)],
                                           cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout, check=True)
                        trial = json.loads(result_path.read_text(encoding="utf8"))
                        trial.update(size=size, workerWallMs=(time.perf_counter() - started) * 1000)
                        report["trials"].append(trial)
                        report["summary"] = summarize(report["trials"])
                        write_json(report_path, report)
                        print(size, query, variant, [(sample["temperature"], round(sample["searchWallMs"], 2)) for sample in trial["samples"]], flush=True)
        if source_hashes() != report["sourceHashes"] or any(file_stamp(Path(path)) != stamp for path, stamp in stamps.items()):
            raise AssertionError("Code or shared vectors changed during benchmark")
        report["status"] = "prepared" if args.prepare_only else "complete"
    except BaseException as error:
        report.update(status="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        write_json(report_path, report)
    return 0


class BenchmarkContractTests(unittest.TestCase):
    def test_transient_sidecar_does_not_resolve_disappearing_leaf(self):
        target = CACHE / 'vanished-test.sqlite3-wal'
        original = Path.resolve
        def resolve(path, *args, **kwargs):
            return path.parent if path == target else original(path, *args, **kwargs)
        with patch.object(Path, 'resolve', resolve):
            self.assertEqual(ordinary_path(target, transient=True), target)

    def test_transient_sidecar_still_rejects_hardlinks(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            source, alias = Path(folder) / 'source', Path(folder) / 'app.sqlite3-wal'
            source.write_bytes(b'not a database')
            os.link(source, alias)
            with self.assertRaises(ValueError):
                ordinary_path(alias, transient=True)

    def test_disappearing_sqlite_sidecar_is_not_a_path_violation(self):
        target = CACHE / 'vanished-test.sqlite3-wal'
        with patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'stat', side_effect=FileNotFoundError()):
            self.assertEqual(ordinary_path(target), target)

    def test_resume_keeps_fixtures_but_accepts_explicit_measurement_options(self):
        previous = {"sizes": [500000, 1000000], "queries": ["armor"], "rounds": 1, "coldRounds": 1}
        args = argparse.Namespace(sizes=["current"], queries=["armor", "sword ringing"], rounds=3, cold_rounds=2)
        resolve_measurement_options(args, previous)
        self.assertEqual(args.sizes, ["500000", "1000000"])
        self.assertEqual(args.queries, ["armor", "sword ringing"])
        self.assertEqual((args.rounds, args.cold_rounds), (3, 2))
        args = argparse.Namespace(sizes=["current"], queries=None, rounds=None, cold_rounds=None)
        resolve_measurement_options(args, previous)
        self.assertEqual((args.queries, args.rounds, args.cold_rounds), (["armor"], 1, 1))
        args = argparse.Namespace(sizes=["current"], queries=None, rounds=None, cold_rounds=None)
        resolve_measurement_options(args, None)
        self.assertEqual((args.rounds, args.cold_rounds), (3, 1))

    def test_legacy_merge_preserves_maximum_ties_and_clamping(self):
        self.assertIn("legacy_merge", globals(), "Legacy merge baseline is not implemented")
        import numpy as np
        parts = [(np.array([3, 1, 2]), np.array([.5, -2., .5])),
                 (np.array([3, 1]), np.array([.4, -1.5]))]
        self.assertEqual(legacy_merge(parts, 3, False), [(2, .5), (3, .5), (1, -1)])
        self.assertEqual(legacy_merge(parts, 3, True), [(2, .5), (3, .5), (1, -1.5)])
        self.assertEqual(legacy_merge(parts, 0, False), [])

    def test_sizes_are_explicit_and_bounded(self):
        self.assertIn("parse_sizes", globals(), "Size selection is not implemented")
        self.assertEqual(parse_sizes(["current", "500k", "1m"]), ["current", 500000, 1000000])
        self.assertEqual(parse_sizes(["238395", "500000", "500k"]), ["current", 500000])
        with self.assertRaises(ValueError):
            parse_sizes(["2000000"])

    def test_production_and_input_roots_are_rejected_as_outputs(self):
        self.assertIn("validate_output", globals(), "Output isolation is not implemented")
        for path in (PROJECT / "portable", CACHE, SOURCE, SOURCE.parent):
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_output(path)

    def test_snapshot_parity_is_byte_exact_not_only_membership(self):
        self.assertIn("require_snapshot_parity", globals(), "Snapshot parity is not implemented")
        require_snapshot_parity(b"ordered-float64-rows", b"ordered-float64-rows")
        with self.assertRaises(AssertionError):
            require_snapshot_parity(b"ordered-float64-rows", b"reordered-float64-rows")

    def test_backup_and_worker_sqlite_isolation(self):
        with tempfile.TemporaryDirectory(prefix="scalable-test-", dir=CACHE) as directory:
            root = Path(directory)
            source, destination = root / "source.sqlite3", root / "data/copy.sqlite3"
            destination.parent.mkdir()
            with closing(sqlite3.connect(source)) as connection:
                connection.execute("CREATE TABLE proof(value)")
                connection.execute("INSERT INTO proof VALUES(7)")
                connection.commit()
            before = source.read_bytes()
            backup_sqlite(source, destination)
            self.assertEqual(before, source.read_bytes())
            with isolated_sqlite(destination.parent):
                with closing(sqlite3.connect(destination.as_uri() + "?mode=ro", uri=True)) as connection:
                    self.assertEqual(connection.execute("SELECT value FROM proof").fetchone()[0], 7)
                    with self.assertRaises(sqlite3.DatabaseError):
                        connection.execute("ATTACH DATABASE ? AS unsafe", (str(source),))
                with self.assertRaises(ValueError):
                    sqlite3.connect(source)

    def test_tiny_copied_service_profiles_exercise_both_hooks(self):
        import numpy as np
        with tempfile.TemporaryDirectory(prefix="scalable-service-test-", dir=CACHE) as directory:
            root = Path(directory)
            vector_path = root / "vectors.bin"
            matrix = np.random.default_rng(12).standard_normal((32, 512)).astype(np.float32)
            matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
            matrix.tofile(vector_path)
            baseline_data, optimized_data = root / "baseline/data", root / "optimized/data"
            build_synthetic(baseline_data, 16, vector_path)
            clone_catalog(baseline_data, optimized_data)
            embeddings, _ = embeddings_for(["armor"], None)
            for variant, data in (("baseline", baseline_data), ("optimized", optimized_data)):
                config = {"output": str(root), "data": str(data), "query": "armor", "variant": variant,
                          "rounds": 1, "coldRound": 0, "expected": str(root / "oracle.bin"),
                          "result": str(root / (variant + ".json")), "synthetic": True,
                          "embedding": embeddings["armor"], "fusionReady": True, "sourceHashes": source_hashes()}
                config_path = root / (variant + ".config.json")
                write_json(config_path, config)
                run_worker(config_path)
                result = json.loads(Path(config["result"]).read_text(encoding="utf8"))
                self.assertEqual(len(result["samples"]), 2)
                for sample in result["samples"]:
                    self.assertEqual(sample["snapshotRows"], 16)
                    self.assertEqual(sample["mergeCalls"], 1)
                    self.assertEqual(sample["fusionCalls"], 1)
                    self.assertTrue(sample["history"]["drained"])


if __name__ == "__main__":
    raise SystemExit(main())

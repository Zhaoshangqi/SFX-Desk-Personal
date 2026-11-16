"""Explicit, E-cache-only A/B of preserved metadata; never opens the original index."""

import sys

sys.dont_write_bytecode = True

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"

from quality_source_snapshot import plain_path
from sfx_model_kit.retrieval_projection import (
    FTS_TOKENIZER, PROJECTION_POLICY, RETRIEVAL_FIELDS, project_imported_retrieval,
)


PROJECT = Path(__file__).resolve().parents[1]
CACHE = PROJECT / ".cache"
CHINESE_QUERY = "FPS游戏中主角修甲时铁板与衣服接触摩擦声"


def cache_path(value):
    path = plain_path(value)
    if path.drive.lower() != "e:" or not path.is_relative_to(CACHE):
        raise PermissionError("Diagnostic inputs and outputs must stay inside the E project .cache")
    return path


def snapshot_uri(value):
    path = cache_path(value)
    for suffix in ("-wal", "-journal"):
        sidecar = plain_path(str(path) + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("Nonempty snapshot sidecar: capture/checkpoint a new owned copy first")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.as_uri() + "?mode=ro&immutable=1"


def read_snapshot(value):
    connection = sqlite3.connect(snapshot_uri(value), uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    connection.execute("PRAGMA temp_store=MEMORY")
    connection.execute("BEGIN")
    return connection


def checksum(path):
    with Path(path).open("rb") as source:
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path):
    return json.loads(cache_path(path).read_text(encoding="utf-8"))


def own_expression(query):
    if len(query) > 1024:
        raise ValueError("Query exceeds own FTS limit")
    if '"' in query or re.search(r"\b(?:AND|OR|NOT)\b|\w+:", query):
        return query
    return " AND ".join('"' + word.replace('"', '""') + '"*' for word in query.split()[:32])


def fuse(keyword_ids, semantic_ids):
    scores = {}
    for sequence in (keyword_ids, semantic_ids):
        for rank, file_id in enumerate(sequence, 1):
            scores[file_id] = scores.get(file_id, 0.0) + 1.0 / (60 + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def restrict_semantic(semantic_ids, keyword_ids):
    hits = set(keyword_ids)
    return [file_id for file_id in semantic_ids if file_id in hits]


def agreement(ranked_ids, reference_ids):
    positions = {file_id: rank for rank, file_id in enumerate(ranked_ids, 1)}
    reference = set(reference_ids)
    overlaps = {str(limit): len(set(ranked_ids[:limit]) & reference) for limit in (10, 25, 50)}
    return {
        "referenceFirstRank": positions.get(reference_ids[0]) if reference_ids else None,
        "referenceOverlapAt": overlaps,
        "referenceRecallAt": {limit: count / len(reference) if reference else None for limit, count in overlaps.items()},
        "exactPrefixMatches": sum(actual == expected for actual, expected in zip(ranked_ids, reference_ids)),
        "referenceRanks": [positions.get(file_id) for file_id in reference_ids],
    }


def lexical(connection, table, expressions, allowed):
    if table not in ("detail_fts", "candidate_fts"):
        raise ValueError("Unsupported diagnostic table")
    scores = {}
    counts = []
    for expression in expressions:
        rows = connection.execute(f"SELECT rowid,bm25({table}) FROM {table} WHERE {table} MATCH ?", (expression,))
        matched = 0
        for file_id, negative_score in rows:
            if file_id in allowed:
                matched += 1
                scores[file_id] = max(scores.get(file_id, 0), -negative_score)
        counts.append({"expression": expression, "eligibleMatches": matched})
    ranked = sorted(scores, key=lambda file_id: (-scores[file_id], file_id))
    return ranked, scores, counts


def build_projection(owned, candidate):
    fields_sql = ",".join("original_file." + field for field in RETRIEVAL_FIELDS)
    indexed_sql = ",".join("original_fts." + field for field in RETRIEVAL_FIELDS)
    statement = (
        "SELECT local.id,local.file_name,local.available,details.source_id,details.metadata_json,"
        "original_file.id,original_file.index_status,original_file.ingest_state,original_file.is_primary,"
        "original_fts.file_id," + fields_sql + "," + indexed_sql +
        " FROM audio_files local JOIN audio_details details ON details.file_id=local.id "
        "LEFT JOIN original.audio_files original_file ON original_file.id=details.source_id "
        "LEFT JOIN original.audio_files_fts original_fts ON original_fts.rowid=original_file.rowid ORDER BY local.id"
    )
    candidate.execute("CREATE VIRTUAL TABLE candidate_fts USING fts5(file_id UNINDEXED,"
                      + ",".join(RETRIEVAL_FIELDS) + ",tokenize='" + FTS_TOKENIZER + "')")
    insert = "INSERT INTO candidate_fts(rowid,file_id," + ",".join(RETRIEVAL_FIELDS) + ") VALUES (" + ",".join("?" for _ in range(13)) + ")"
    stats = Counter()
    nonempty = Counter()
    files = {}
    allowed = set()
    cursor = owned.execute(statement)
    while rows := cursor.fetchmany(500):
        batch = []
        for row in rows:
            file_id, filename, available, source_id, raw, original_id, status, ingest, primary, indexed_id = row[:10]
            if not original_id or original_id != source_id or source_id in files:
                raise ValueError("Original/imported source mapping is missing or duplicated")
            values = project_imported_retrieval(raw, source_id=source_id)
            original_values = tuple("" if value is None else value for value in row[10:21])
            if values != original_values or values[0] != filename:
                raise ValueError(f"Preserved projection differs from the pinned original: local id {file_id}")
            metadata = json.loads(raw)
            if metadata.get("is_primary") != primary:
                raise ValueError("Preserved primary eligibility differs from pinned original")
            native_indexed = status is not None and status != "invalid" and ingest is not None and ingest >= 1
            if native_indexed:
                if indexed_id != source_id or values != tuple(row[21:32]):
                    raise ValueError(f"Stored original FTS content differs: local id {file_id}")
                stats["exactStoredOriginalFtsRows"] += 1
            elif indexed_id is not None:
                raise ValueError("Unexpected original FTS row outside observed ingest predicate")
            if available and not (primary is False or type(primary) in (int, float) and primary == 0):
                allowed.add(file_id)
            stats["exactPreservedOriginalRows"] += 1
            stats["bothKeywordsAndSearchTextNonempty"] += bool(values[1] and values[7])
            stats["bothKeywordsAndDifferentSearchText"] += bool(values[1] and values[7] and values[1] != values[7])
            nonempty.update(field for field, value in zip(RETRIEVAL_FIELDS, values) if value)
            files[source_id] = {"id": file_id, "sourceId": source_id, "fileName": filename}
            batch.append((file_id, source_id, *values))
        candidate.executemany(insert, batch)
    candidate.commit()
    counts = {name: owned.execute("SELECT count(*) FROM " + name).fetchone()[0]
              for name in ("audio_files", "audio_details", "detail_fts", "original.audio_files", "original.audio_files_fts")}
    if any(counts[name] != len(files) for name in ("audio_files", "audio_details", "detail_fts", "original.audio_files")):
        raise ValueError("A/B requires complete one-to-one corpus coverage")
    if counts["original.audio_files_fts"] != stats["exactStoredOriginalFtsRows"]:
        raise ValueError("Not all stored original FTS rows were verified")
    return files, allowed, {**stats, "counts": counts, "nonemptyFieldCounts": dict(nonempty), "eligiblePrimaryAvailable": len(allowed)}


def run(arguments):
    output = cache_path(arguments.output_dir)
    if output.exists():
        raise FileExistsError("Evidence output directory must be new")
    paths = {name: cache_path(getattr(arguments, name)) for name in
             ("owned_snapshot", "original_snapshot", "query_evidence", "armor_evidence", "baseline_report", "mapping_receipt")}
    before = {name: checksum(path) for name, path in paths.items()}
    baseline = load_json(paths["baseline_report"])
    chinese = load_json(paths["query_evidence"])
    armor = load_json(paths["armor_evidence"])
    mapping = load_json(paths["mapping_receipt"])
    if baseline["query"] != CHINESE_QUERY or chinese["history"]["query"] != CHINESE_QUERY:
        raise ValueError("Exact Chinese query provenance mismatch")
    translated = baseline["translation"]["translated"]
    if not isinstance(translated, str) or not translated.strip():
        raise ValueError("A captured translation is required; do not silently retranslate")
    model_root = plain_path(arguments.model_root)
    if not model_root.is_relative_to(PROJECT / "models"):
        raise PermissionError("Only existing project models are allowed")
    output.mkdir()
    started = time.perf_counter()
    report = {
        "policy": PROJECTION_POLICY, "observedAtUtc": datetime.now(timezone.utc).isoformat(),
        "inputPaths": {name: str(path) for name, path in paths.items()}, "inputSha256": before,
        "scope": "Owned/pinned E snapshots only; two text inferences; no catalog/history/profile writes",
        "limits": [
            "Default SQLite BM25 weights; native MATCH weighting and final scoring are unknown.",
            "Own literal-prefix query and equal RRF k=60; not claimed to be native precise search.",
            "Both indexes use the same existing owned FTS corpus to isolate fields. Original FTS has a narrower ingest predicate.",
            "Both arms retain the same primary/available scope. Paths are excluded only from the candidate projection.",
            "Saved original top50 and visible prefix are rank-agreement references, not independent relevance labels.",
            "Captured own Chinese translation is held constant; no new templates, padding, translation or fusion tuning.",
            "Lexical-gated semantic order is a separate hypothesis test, without RRF or a zero-hit fallback; not native formula evidence.",
        ],
        "exactNativeParityProven": False, "productionIntegration": False,
    }
    with ExitStack() as stack:
        owned = read_snapshot(paths["owned_snapshot"])
        stack.callback(owned.close)
        owned.execute("ATTACH DATABASE ? AS original", (snapshot_uri(paths["original_snapshot"]),))
        candidate = sqlite3.connect(":memory:")
        stack.callback(candidate.close)
        candidate.execute("PRAGMA temp_store=MEMORY")
        files, allowed, report["projectionVerification"] = build_projection(owned, candidate)
        print(json.dumps({"projectionVerification": report["projectionVerification"]}), flush=True)
        by_id = {record["id"]: record for record in files.values()}
        generations = owned.execute("SELECT * FROM vector_generations WHERE state='active'").fetchall()
        if len(generations) != 1 or generations[0]["id"] != mapping["generation"]:
            raise ValueError("Diagnostic requires the single verified active generation")
        generation = generations[0]
        matrix_path = cache_path(generation["matrix_path"])
        local_ids = load_json(generation["ids_path"])
        source_ids = cache_path(matrix_path.parent / "ids.txt").read_text(encoding="utf-8").splitlines()
        vector_rows = owned.execute("SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index", (generation["id"],)).fetchall()
        if len(vector_rows) != len(source_ids) or len(vector_rows) != len(local_ids) or len(vector_rows) != generation["row_count"]:
            raise ValueError("Vector mapping length mismatch")
        for expected_index, row in enumerate(vector_rows):
            if row[0] != expected_index or row[1] != int(local_ids[expected_index]) or files[source_ids[expected_index]]["id"] != row[1]:
                raise ValueError("Vector row/source/local ID mismatch")
        vector_hash = checksum(matrix_path)
        source_ids_hash = checksum(matrix_path.parent / "ids.txt")
        if vector_hash != mapping["checksums"]["vectors.bin"] or source_ids_hash != mapping["checksums"]["ids.txt"]:
            raise ValueError("Vector bytes or source IDs differ from the pinned mapping receipt")
        report["vectorVerification"] = {"generation": generation["id"], "matrixPath": str(matrix_path),
                                        "allRowsMapped": len(vector_rows), "matrixSha256": vector_hash,
                                        "sourceIdsSha256": source_ids_hash, "localIdsSha256": checksum(generation["ids_path"])}
        import numpy as np
        from sfx_model_kit.runtime import ClapRuntime

        runtime = ClapRuntime(model_root, providers=["CPUExecutionProvider"], intra_op_threads=1, text_cache_capacity=0)
        report["modelSha256"] = {"text": checksum(runtime.paths.text_encoder), "tokenizer": checksum(runtime.paths.text_tokenizer)}
        if generation["dimension"] != 512 or matrix_path.stat().st_size != len(vector_rows) * 512 * 4:
            raise ValueError("Vector dimensions/size mismatch")
        matrix = np.memmap(matrix_path, dtype="<f4", mode="r", shape=(len(vector_rows), 512))
        cases = [("armor", "armor", armor["saved_results"], 11),
                 (CHINESE_QUERY, translated, chinese["saved_results"], 13)]
        report["cases"] = []
        for query, text_input, reference_rows, visible_count in cases:
            embedding = runtime.embed_text(text_input).reshape(512)
            scores = np.fmax(matrix @ embedding, -1)
            if not np.isfinite(scores).all():
                raise ValueError("Nonfinite semantic scores")
            semantic_scores = {row[1]: float(scores[row[0]]) for row in vector_rows if row[1] in allowed}
            semantic_ids = sorted(semantic_scores, key=lambda file_id: (-semantic_scores[file_id], file_id))
            reference_ids = [files[row["id"]]["id"] for row in reference_rows]
            expressions = [own_expression(query)]
            if text_input != query:
                expressions.append(own_expression(text_input))
            case = {"queryLiteral": query, "textInput": text_input, "translationReusedFrom": str(paths["baseline_report"]) if query != text_input else None,
                    "expressions": expressions, "semanticCount": len(semantic_ids), "semanticTop50":
                    [{**by_id[file_id], "rank": rank, "semanticScore": semantic_scores[file_id]} for rank, file_id in enumerate(semantic_ids[:50], 1)],
                    "referenceRows": reference_rows, "arms": {}}
            arm_ids = {}
            for arm, connection, table in (("beforeFiveFields", owned, "detail_fts"), ("candidateElevenFields", candidate, "candidate_fts")):
                keyword_ids, keyword_scores, term_counts = lexical(connection, table, expressions, allowed)
                ranked = fuse(keyword_ids, semantic_ids)
                ranked_ids = [file_id for file_id, _ in ranked]
                gated_ids = restrict_semantic(semantic_ids, keyword_ids)
                arm_ids[arm] = set(keyword_ids)
                case["arms"][arm] = {
                    "keywordCount": len(keyword_ids), "termCounts": term_counts,
                    "keywordReference50": agreement(keyword_ids, reference_ids), "hybridReference50": agreement(ranked_ids, reference_ids),
                    "hybridVisiblePrefix": agreement(ranked_ids, reference_ids[:visible_count]),
                    "lexicalGatedSemantic": {
                        "count": len(gated_ids), "reference50": agreement(gated_ids, reference_ids),
                        "visiblePrefix": agreement(gated_ids, reference_ids[:visible_count]),
                        "top50": [{**by_id[file_id], "rank": rank, "semanticScore": semantic_scores[file_id]}
                                  for rank, file_id in enumerate(gated_ids[:50], 1)],
                    },
                    "keywordTop50": [{**by_id[file_id], "rank": rank, "keywordScore": keyword_scores[file_id]} for rank, file_id in enumerate(keyword_ids[:50], 1)],
                    "hybridTop50": [{**by_id[file_id], "rank": rank, "rrfScore": score, "semanticScore": semantic_scores.get(file_id),
                                     "keywordScore": keyword_scores.get(file_id)} for rank, (file_id, score) in enumerate(ranked[:50], 1)],
                }
            gained = sorted(arm_ids["candidateElevenFields"] - arm_ids["beforeFiveFields"])
            lost = sorted(arm_ids["beforeFiveFields"] - arm_ids["candidateElevenFields"])
            case["keywordCoverageChange"] = {"gainedCount": len(gained), "lostCount": len(lost),
                                             "gainedFirst50ById": [by_id[file_id] for file_id in gained[:50]],
                                             "lostFirst50ById": [by_id[file_id] for file_id in lost[:50]]}
            if query == "armor":
                case["candidateFieldMatches"] = {
                    field: len(lexical(candidate, "candidate_fts", [field + " : " + expressions[0]], allowed)[0]) for field in RETRIEVAL_FIELDS}
            report["cases"].append(case)
            print(json.dumps({"query": query, "arms": {arm: {key: values[key] for key in ("keywordCount", "hybridReference50", "hybridVisiblePrefix")}
                                                       for arm, values in case["arms"].items()}, "coverage": case["keywordCoverageChange"]}), flush=True)
        del matrix
    after = {name: checksum(path) for name, path in paths.items()}
    report["inputsUnchanged"] = before == after
    report["secondsNotBenchmark"] = time.perf_counter() - started
    if not report["inputsUnchanged"]:
        raise ValueError("Pinned evidence changed during diagnostic")
    with (output / "report.json").open("x", encoding="utf-8") as destination:
        json.dump(report, destination, ensure_ascii=False, indent=2)
    print("report=" + str(output / "report.json"), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-ab", action="store_true", help="Explicitly opt in to isolated diagnostic inference")
    for name in ("owned-snapshot", "original-snapshot", "query-evidence", "armor-evidence", "baseline-report", "mapping-receipt", "model-root", "output-dir"):
        parser.add_argument("--" + name, required=True)
    arguments = parser.parse_args()
    if not arguments.run_ab:
        parser.error("--run-ab is required; this candidate is not integrated into production")
    run(arguments)


if __name__ == "__main__":
    main()

import sys

sys.dont_write_bytecode = True

import argparse
import copy
import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np

from collect_search_quality import IsolationGuard, PROJECT, QA_DATABASE, database_state, finalize_checks, plain_path, result_evidence, sha256, source_hashes
from benchmark_search_scopes import drain_history, platform_import_guard
from quality_source_snapshot import capture_sqlite_snapshot


QUERIES = ("metal", "metal -wood", "metal or wood", "whoosh", "wav", "")


def model_manifest(models):
    return {path.relative_to(models).as_posix(): sha256(plain_path(path)) for path in sorted(models.rglob("*")) if path.is_file()}


def timing_summary(values):
    percentile = float(np.percentile(values, 95))
    eligible = len(values) >= 20
    return {"medianMs": float(np.median(values)), "p95Ms": percentile, "keywordDevelopmentBudgetMs": 250,
            "percentileAcceptanceEligible": eligible, "withinKeywordBudget": bool(percentile <= 250) if eligible else None}


def verify_semantic_parent(rows, response, expected_ids):
    expected = np.sort(np.asarray(expected_ids, dtype=np.int64))
    retrieval = response.get("retrieval", {})
    if (not len(expected) or response.get("total") != len(expected) or len(rows) != len(expected)
            or not np.array_equal(np.sort(rows["id"]), expected) or not np.isfinite(rows["semantic"]).all()
            or retrieval.get("requestedMode") != "all" or retrieval.get("applied") is not False
            or retrieval.get("threshold") is not None or retrieval.get("semanticCandidateCount") != len(expected)
            or retrieval.get("acceptedCount") != len(expected)):
        raise ValueError("Semantic parent must contain the complete ungated active-vector workload")
    return {"expectedCount": len(expected), "observedCount": len(rows), "completeActiveVectorIds": True,
            "eligibleIdsSha256": hashlib.sha256(expected.astype("<i8").tobytes()).hexdigest()}


def verify_refinement(response, parent_metadata, parent_options, parent_count, matched_count):
    origin = {"mode": parent_metadata.get("mode"), "query": parent_metadata.get("query", ""),
              "translatedQuery": parent_metadata.get("translatedQuery"), "retrieval": parent_metadata.get("retrieval"),
              "personalizationMode": parent_metadata.get("personalizationMode", "neutral"),
              "personalizationPolicy": parent_metadata.get("personalizationPolicy"), "referenceId": parent_options.get("referenceId"),
              **({"externalReference": parent_metadata["externalReference"]} if "externalReference" in parent_metadata else {})}
    expected = {"version": 1, "policy": "keyword-refinement-v1", "projectionPolicy": "soundseeker-fields-native-fallback-v1",
                "orderPolicy": "parent", "eligibleCount": parent_count, "matchedCount": matched_count, "scoreOrigin": origin}
    if (response.get("refinement") != expected or response.get("scopeTotal") != parent_count
            or response.get("warning") != parent_metadata.get("warning") or "retrieval" in response):
        raise ValueError("Refinement diagnostics or inherited provenance differ")
    return copy.deepcopy(expected)


def verify_subset_rows(expected, observed):
    if expected.dtype != observed.dtype or expected.shape != observed.shape or expected.tobytes() != observed.tobytes():
        raise ValueError("Refinement full membership, parent order or component scores differ")
    return {"count": len(observed), "fullRowsExact": True, "fullRowsSha256": hashlib.sha256(observed.tobytes()).hexdigest()}


def verify_migration_inputs(before, after):
    previous = before["schemaMigrations"]
    current = after["schemaMigrations"]
    if ([row[0] for row in previous] not in (list(range(1, 7)), list(range(1, 8)))
            or [row[0] for row in current] != list(range(1, 8)) or current[:len(previous)] != previous
            or any(not isinstance(row[1], str) or not row[1].strip() for row in current)
            or any(before[field] != after[field] for field in ("counts", "catalogInputsSha256", "vectors"))):
        raise ValueError("Owned migration must only append schema7 without changing catalog or vectors")
    return {"fromVersion": len(previous), "toVersion": 7, "catalogAndVectorsUnchanged": True,
            "beforeMigrations": previous, "afterMigrations": current}


def cache_delta(before, after):
    result = {field: after[field] - before[field] for field in ("hits", "misses", "projectedRows", "heavyRows", "admittedRows", "bypassedRows")}
    if any(value < 0 for value in result.values()):
        raise ValueError("Cache statistics must be monotonic during a measurement")
    return result


def mutation_and_capacity_checks(service, parent, expected, report):
    from sfx_model_kit.keyword_projection_cache import KeywordProjectionCache
    cache = service.keyword_projection_cache
    parent_ids = parent.rows["id"].tolist()
    selected = parent_ids[:16]
    query = "qqprojectionprobe" + uuid.uuid4().hex
    initial = service.search(query, mode="keyword", within_session=parent.token, limit=50)
    if initial["total"] != 0:
        raise ValueError("Unique mutation sentinel unexpectedly exists")
    retained_all = cache.retained_rows == len(parent_ids)
    with closing(sqlite3.connect(service.database)) as writer:
        saved = writer.execute("SELECT file_id,metadata_json FROM audio_details WHERE file_id IN (" + ",".join("?" for _ in selected) + ")", selected).fetchall()
        if len(saved) != 16:
            raise ValueError("Sparse workload requires sixteen existing detail rows")
        identity = writer.execute("SELECT revision FROM catalog_identity_revisions WHERE id=1").fetchone()[0]
        try:
            writer.executemany("UPDATE audio_details SET metadata_json=? WHERE file_id=?", [(json.dumps({"sm_description": query}), file_id) for file_id in selected])
            writer.commit()
            before = cache.statistics
            started = time.perf_counter()
            response = service.search(query, mode="keyword", within_session=parent.token, limit=50)
            elapsed = (time.perf_counter() - started) * 1000
            delta = cache_delta(before, cache.statistics)
            proof = verify_subset_rows(parent.rows[:16], service.search_sessions.get(response["sessionId"]).rows)
            verify_refinement(response, parent.metadata, parent.executed_options, len(parent_ids), 16)
            if retained_all and (delta["heavyRows"] != 16 or delta["projectedRows"] != 16):
                raise ValueError("Sparse metadata update rebuilt unchanged retained projections")
            if writer.execute("SELECT revision FROM catalog_identity_revisions WHERE id=1").fetchone()[0] != identity:
                raise ValueError("Metadata-only mutation changed identity revision")
            report["sparseUpdate"] = {"changedRows": 16, "retainedAllParent": retained_all, "ms": elapsed, "cache": delta, "proof": proof, "identityRevisionUnchanged": True}
        finally:
            writer.executemany("UPDATE audio_details SET metadata_json=? WHERE file_id=?", [(raw, file_id) for file_id, raw in saved])
            writer.commit()
    restored = service.search("metal", mode="keyword", within_session=parent.token, limit=50)
    report["sparseUpdate"]["restoredProof"] = verify_subset_rows(expected["metal"], service.search_sessions.get(restored["sessionId"]).rows)
    bounded = KeywordProjectionCache(service.database, max_rows=1000, max_bytes=1024 * 1024)
    service.keyword_projection_cache = bounded
    try:
        entries = []
        for iteration in range(2):
            before = bounded.statistics
            started = time.perf_counter()
            response = service.search("metal", mode="keyword", within_session=parent.token, limit=50)
            elapsed = (time.perf_counter() - started) * 1000
            delta = cache_delta(before, bounded.statistics)
            entries.append({"iteration": iteration, "ms": elapsed, "cache": delta,
                            "proof": verify_subset_rows(expected["metal"], service.search_sessions.get(response["sessionId"]).rows)})
        if (entries[1]["cache"]["hits"] != bounded.retained_rows
                or entries[1]["cache"]["projectedRows"] != len(parent_ids) - bounded.retained_rows
                or bounded.retained_bytes > bounded.max_bytes or bounded.retained_rows > bounded.max_rows):
            raise ValueError("Over-capacity scan lost stable retained hits or exceeded capacity")
        report["overCapacity"] = {"maxRows": bounded.max_rows, "maxBytes": bounded.max_bytes,
                                 "retainedRows": bounded.retained_rows, "retainedBytes": bounded.retained_bytes, "observations": entries}
    finally:
        bounded.clear()
        service.keyword_projection_cache = cache


def run(samples, models):
    with platform_import_guard():
        from sfx_model_kit.desktop_service import DesktopService
        from sfx_model_kit.keyword_refinement import compile_keyword_query, keyword_text
        from sfx_model_kit.runtime import ClapRuntime
        from sfx_model_kit.desktop_store import initialize
        from sfx_model_kit.keyword_projection_cache import trusted_schema
    directory = PROJECT / ".cache" / ("keyword-refinement-benchmark-" + uuid.uuid4().hex)
    plain_path(directory).mkdir()
    data = directory / "data"
    data.mkdir()
    os.environ.update(TEMP=str(directory), TMP=str(directory), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    source_before = capture_sqlite_snapshot(QA_DATABASE, data / "app.sqlite3")
    with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Copied catalog failed integrity check")
    inputs_before = database_state(data / "app.sqlite3")
    model_hashes = model_manifest(models)
    sources = {**source_hashes(), Path(__file__).relative_to(PROJECT).as_posix(): sha256(__file__),
               "scripts/collect_search_quality.py": sha256(Path(__file__).with_name("collect_search_quality.py"))}
    report = {"version": 1, "collectionComplete": False, "samplesPerQuery": samples, "sourceBefore": source_before,
              "clonedInputsBefore": inputs_before, "sourceHashes": sources, "modelRoot": str(models), "modelHashes": model_hashes, "results": {}, "historyDrains": [],
              "limits": "Current Python service only. One actual semantic parent, then keyword-only full-parent refinements. Independent metadata traversal reuses the unit-tested pure predicate/projection, not an original-product oracle. Timers exclude proof/history. No original audio decoding/GUI/DAW. Samples share process and OS caches; first is not disk-cold.",
              "desktopControlled": False, "dawDropTested": False, "fullPerformanceParityProven": False}
    service = None
    guard = IsolationGuard(directory, {data / "app.sqlite3", data / "search-history.sqlite3"})
    original_connect = sqlite3.connect

    def forbidden(*args, **kwargs):
        raise PermissionError("Keyword-refinement benchmark forbids source audio and additional model/translation calls")

    def guarded_connect(*args, **kwargs):
        return guard.connect(original_connect, *args, **kwargs)

    try:
        sys.addaudithook(guard)
        with patch.object(sqlite3, "connect", guarded_connect), patch.object(DesktopService, "file_path", forbidden), patch.object(ClapRuntime, "embed_audio", forbidden):
            pre_migration = inputs_before
            with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
                identity_before = connection.execute("SELECT revision FROM catalog_identity_revisions WHERE id=1").fetchone()[0]
            initialize(data / "app.sqlite3")
            inputs_before = database_state(data / "app.sqlite3")
            report["ownedMigration"] = verify_migration_inputs(pre_migration, inputs_before)
            with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
                connection.execute("BEGIN")
                valid = connection.execute("SELECT count(*) FROM audio_files a LEFT JOIN catalog_keyword_revisions r ON r.file_id=a.id WHERE typeof(r.revision)='blob' AND length(r.revision)=16").fetchone()[0]
                total = connection.execute("SELECT count(*) FROM audio_files").fetchone()[0]
                identity_after = connection.execute("SELECT revision FROM catalog_identity_revisions WHERE id=1").fetchone()[0]
                if trusted_schema(connection) is None or valid != total or identity_after != identity_before:
                    raise ValueError("Owned schema7 migration failed revision trust/backfill or changed identity")
                report["ownedMigration"].update(validRevisionRows=valid, allFileRows=total, identityRevisionUnchanged=True)
            report["clonedInputsBefore"] = inputs_before
            service = DesktopService(data, models)
            parent_result = service.search("a heavy metal door slams shut", mode="semantic", limit=50)
            if parent_result.get("warning"):
                raise ValueError("Semantic parent is degraded: " + parent_result["warning"])
            report["parent"] = result_evidence(service, parent_result)
            parent = service.search_sessions.get(parent_result["sessionId"])
            parent_rows = parent.rows.copy()
            with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
                eligible_ids = [row[0] for row in connection.execute("SELECT DISTINCT v.file_id FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1")]
            report["parentAdmission"] = verify_semantic_parent(parent_rows, parent_result, eligible_ids)
            if len(eligible_ids) != inputs_before["counts"]["activeVectorFiles"]:
                raise ValueError("Semantic workload changed since input snapshot")
            drain_history(service.history, report, "semantic-parent", receipt_ids=[parent_result["historyReceipt"]["receiptId"]])
            service.models = forbidden
            service.translate = forbidden
            with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
                connection.row_factory = sqlite3.Row
                records = {}
                for row in connection.execute("SELECT a.id,a.file_name,d.description,d.keywords,d.ucs_category,d.ucs_subcategory,d.metadata_json FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id WHERE a.available=1"):
                    metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
                    fallback = {field: row[field] for field in ("description", "keywords", "ucs_category", "ucs_subcategory")}
                    records[row["id"]] = keyword_text(row["file_name"], metadata, fallback)
            expected = {}
            for query in QUERIES:
                predicate = compile_keyword_query(query)
                positions = [index for index, file_id in enumerate(parent_rows["id"]) if int(file_id) in records and predicate.matches(records[int(file_id)])]
                expected[query] = parent_rows[np.asarray(positions, dtype=np.int64)].copy()
            del records
            for query in QUERIES:
                values = []
                entry = {"query": query, "measurementsMs": values, "cacheObservations": [], "allFullRowsExact": True, "allRefinementDiagnosticsExact": True}
                report["results"][query or "<empty>"] = entry
                for iteration in range(samples + 1):
                    cache_before = service.keyword_projection_cache.statistics
                    started = time.perf_counter()
                    response = service.search(query, mode="keyword", within_session=parent.token, limit=50)
                    elapsed = (time.perf_counter() - started) * 1000
                    cache = service.keyword_projection_cache
                    entry["cacheObservations"].append({"iteration": iteration, **cache_delta(cache_before, cache.statistics),
                                                       "retainedRows": cache.retained_rows, "retainedBytes": cache.retained_bytes})
                    snapshot = service.search_sessions.get(response["sessionId"])
                    proof = verify_subset_rows(expected[query], snapshot.rows)
                    diagnostics = verify_refinement(response, parent.metadata, parent.executed_options, len(parent_rows), len(expected[query]))
                    if iteration == 0:
                        entry.update(firstMs=elapsed, evidence=result_evidence(service, response), fullProof=proof, refinement=diagnostics)
                    else:
                        values.append(elapsed)
                    if iteration in (0, samples):
                        print(json.dumps({"query": query, "iteration": iteration, "ms": round(elapsed, 3), "count": len(snapshot.rows)}, ensure_ascii=False), flush=True)
                entry.update(timing_summary(values))
            report["cacheBeforeMutation"] = {"statistics": service.keyword_projection_cache.statistics,
                                             "retainedRows": service.keyword_projection_cache.retained_rows,
                                             "retainedBytes": service.keyword_projection_cache.retained_bytes}
            mutation_and_capacity_checks(service, parent, expected, report)
            drain_history(service.history, report, "final", closing=True)
            service.close()
            service = None
            report["collectionComplete"] = True
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)}
    finally:
        if service is not None:
            try:
                drain_history(service.history, report, "error-close", closing=True)
                service.close()
            except Exception as error:
                report["finalizationError"] = str(error)
        guard.active = False

    def source_check():
        report["sourceAfter"] = capture_sqlite_snapshot(QA_DATABASE)
        return report["sourceAfter"] == source_before

    def clone_check():
        report["clonedInputsAfter"] = database_state(data / "app.sqlite3")
        return report["clonedInputsAfter"] == inputs_before

    finalize_checks(report, {"sourceUnchanged": source_check, "cloneInputsUnchanged": clone_check,
                             "modelsUnchanged": lambda: model_manifest(models) == model_hashes,
                             "sourcesUnchanged": lambda: all(sha256(PROJECT / path) == digest for path, digest in sources.items())})
    target = directory / "report.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(target), "collectionComplete": report["collectionComplete"], "error": report.get("error")}, ensure_ascii=False), flush=True)
    return 0 if report["collectionComplete"] else 1


def main():
    parser = argparse.ArgumentParser(description="Measure complete keyword refinements on a new pinned owned catalog clone")
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=20)
    arguments = parser.parse_args()
    models = plain_path(arguments.models)
    if not models.is_relative_to(PROJECT / "portable-candidates") or not models.is_dir() or not 1 <= arguments.samples <= 100:
        raise ValueError("Use an owned candidate model root and1-100 samples; only20+ supports percentile acceptance")
    return run(arguments.samples, models)


if __name__ == "__main__":
    raise SystemExit(main())

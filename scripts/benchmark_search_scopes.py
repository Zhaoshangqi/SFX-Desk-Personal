"""R2 service-only scope benchmark; run explicitly after competing work finishes."""

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
import time
import traceback
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from statistics import median
from unittest.mock import patch


sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[1]
EXPECTED_PROJECT = Path(r"E:\zhaoshangqi\AI\soundseeker-model-kit")
QA_DATA = PROJECT / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data"
PERSONAL_DATA = PROJECT / "portable/SFX Desk Personal/data"
MODEL_ROOT = PROJECT / "portable/SFX Desk Personal/resources/models"
PAGE_SIZE = 200
HISTORY_TIMEOUT = 5.0
DATABASE_NAMES = ("app.sqlite3", "search-history.sqlite3")
SOURCE_NAMES = (
    "desktop_service.py", "desktop_store.py", "desktop_schema.sql", "runtime.py",
    "vector_search.py", "search_sessions.py", "organization.py", "path_navigation.py",
    "desktop_indexer.py", "studio.py", "personal_backup.py",
    "search_identity.py", "search_tree.py", "search_history.py", "request_context.py",
    "retrieval_policy.py", "search_personalization.py", "catalog_status.py",
)
METHOD = (
    "Sequential Python DesktopService calls only, not a worker or HTTP benchmark. "
    "No audio upload, source-audio reads, model inference, desktop concurrency/queues, "
    "GUI, native drag, or manual listening/search-quality acceptance. Fixtures and "
    "independent expected memberships come from mode=ro/query_only QA catalog reads; "
    "folders use indexed PurePath ancestry, never filesystem traversal. No annotation, "
    "playlist or tag fixtures are created. Normal service initialization and reference "
    "search history writes occur ONLY in the fixed QA primary/history databases and are not deleted. "
    "Exact raw/ro/rw database targets and their WAL/SHM/journal sidecars are checked for redirects; "
    "the schema6 IdentityCache probe alone also uses a private :memory: database. "
    "Wall timings include safety guards, hydration and normal service writes, but exclude "
    "fixture derivation, vector proof, hashes, assertions and bounded history drain/receipt checks. "
    "The normal history projector can overlap calls within each reference batch (at most 128 receipts). "
    "Drains precede scope-history hashes; the logical full history journal is included. "
    "Schema6 identity capture/validation stays enabled. Setup is reported separately. "
    "The first service call is service-first-call-after-preflight, not process/OS/model cold. "
    "The first reference call has an empty service vector cache, but read-only vector proof "
    "and other processes may already have warmed OS pages. Each other family has a separate "
    "first-use primer; only subsequent warm samples enter warm median/p95. No cache flush, "
    "subprocess, baseline launch, thread-setting change or concurrency isolation is performed. "
    "The Windows version import probe uses sys.getwindowsversion rather than launching cmd/ver. "
    "Run after competing performance/tests finish; these guarded timings are not directly "
    "interchangeable with benchmark_search.py. Full structured snapshot bytes are SHA256'd "
    "in row order; top50 means the returned page's first 50 records. Pagination sweeps a "
    "name-sorted snapshot in full, then repeats middle/tail/empty pages. Rejections have "
    "no result snapshot. Reference membership "
    "is independently checked against active mappings, not an independent CLAP quality oracle. "
    "Source hashes cover code; catalog input hashes exclude mutable histories. Vector "
    "size/mtime/device/inode checks detect drift, not cryptographic whole-matrix equivalence."
)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def json_sha(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def source_hashes():
    paths = [PROJECT / "src/sfx_model_kit" / name for name in SOURCE_NAMES]
    paths += [PROJECT / "scripts/benchmark_search.py", Path(__file__).resolve()]
    return {str(path.relative_to(PROJECT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}


def validate_layout(requested):
    require(PROJECT == EXPECTED_PROJECT, "This script is locked to the specified workspace")
    require(requested == QA_DATA and requested.resolve() == QA_DATA,
            "Only the exact isolated QA_DATA path is allowed; no redirected data roots")
    database = QA_DATA / "app.sqlite3"
    require(database.resolve() == database and database.is_file(), "QA database missing or redirected")
    for root in (PERSONAL_DATA, MODEL_ROOT, PROJECT / "reports"):
        require(root.resolve() == root and root.is_dir(), f"Required local directory missing/redirected: {root}")
    validate_database_paths()


def validate_database_paths():
    require(QA_DATA.is_absolute() and ".." not in QA_DATA.parts and QA_DATA.resolve() == QA_DATA,
            "QA database root redirected")
    for name in DATABASE_NAMES:
        for suffix in ("", "-wal", "-shm", "-journal"):
            path = QA_DATA / (name + suffix)
            require(path.resolve() == path, f"QA database or sidecar redirected: {path}")
            try:
                metadata = path.stat()
            except FileNotFoundError:
                continue
            require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                    f"QA database or sidecar must be a regular single-link file: {path}")


@contextmanager
def database_guards():
    validate_database_paths()
    original_connect = sqlite3.connect
    allowed = {str(QA_DATA / name) for name in DATABASE_NAMES}
    uris = {(QA_DATA / name).as_uri() + "?mode=" + mode
            for name in DATABASE_NAMES for mode in ("ro", "rw")}

    def guarded_connect(target, *args, **kwargs):
        value = os.fspath(target)
        require(isinstance(value, str) and (value == ":memory:" or value in allowed or value in uris),
                "Attempt to open a database other than exact QA or private :memory:")
        if value != ":memory:":
            validate_database_paths()
        if value in uris:
            require(kwargs.get("uri", args[6] if len(args) > 6 else False) is True,
                    "Exact QA database URI requires uri=True")
        connection = original_connect(target, *args, **kwargs)
        connection.set_authorizer(lambda action, *unused:
                                  sqlite3.SQLITE_DENY if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
                                  else sqlite3.SQLITE_OK)
        return connection

    with patch.object(sqlite3, "connect", guarded_connect):
        yield


@contextmanager
def readonly_database(name="app.sqlite3"):
    require(name in DATABASE_NAMES, "Read-only database must be exact QA")
    with database_guards():
        connection = sqlite3.connect((QA_DATA / name).as_uri() + "?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            yield connection
        finally:
            connection.close()


def require_idle_jobs(connection):
    require(not connection.execute(
        "SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1"
    ).fetchone(), "QA has an active index job; refuse service startup that would pause it")
    if connection.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='render_jobs'").fetchone():
        require(not connection.execute(
            "SELECT 1 FROM render_jobs WHERE state IN ('running','cancelling') LIMIT 1"
        ).fetchone(), "QA has an active render job; refuse service startup that would interrupt it")


def query_hash(connection, statement):
    checksum = hashlib.sha256()
    for row in connection.execute(statement):
        checksum.update(json.dumps(list(row), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
    return checksum.hexdigest()


def catalog_state():
    with platform_import_guard():
        from sfx_model_kit.search_identity import OBJECT_NAMES, OBJECT_SQL, trusted_revision

    with readonly_database() as connection:
        require_idle_jobs(connection)
        revision = trusted_revision(connection)
        require(revision is not None, "QA must have trusted schema6 migrations and identity objects before service initialization")
        return {
            "schema6": {
                "migrations": [list(row) for row in connection.execute("SELECT version,applied_at FROM schema_migrations ORDER BY version")],
                "identityObjects": [list(row) for row in connection.execute(OBJECT_SQL, OBJECT_NAMES)],
                "identityRevision": revision[0].hex(),
            },
            "keywordInputsSha256": {name: query_hash(connection, f"SELECT rowid,* FROM {name} ORDER BY rowid")
                                    for name in ("detail_fts", "audio_files_fts")},
            "libraries": [dict(row) for row in connection.execute(
                "SELECT id,root_path FROM libraries ORDER BY id")],
            "files": [dict(row) for row in connection.execute(
                "SELECT a.id,a.library_id,a.parent_path,a.file_name,a.path,a.size_bytes,a.modified_ns,"
                "d.ucs_catid,d.channels,d.duration_ms "
                "FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id "
                "WHERE a.available=1 ORDER BY a.id")],
            "generations": [dict(row) for row in connection.execute(
                "SELECT g.id,g.matrix_path,g.row_count,g.dimension,g.embedding_space_id,g.activated_at,"
                "COALESCE(r.revision,0) AS mapping_revision FROM vector_generations g "
                "LEFT JOIN vector_mapping_revisions r ON r.generation_id=g.id "
                "WHERE g.state='active' ORDER BY g.id")],
            "mappings": [list(row) for row in connection.execute(
                "SELECT v.generation_id,v.row_index,v.file_id FROM vector_rows v "
                "JOIN vector_generations g ON g.id=v.generation_id WHERE g.state='active' "
                "ORDER BY v.generation_id,v.row_index")],
        }


def history_hash():
    with readonly_database() as connection:
        primary = {table: query_hash(connection, statement) for table, statement in (
            ("search_history", "SELECT * FROM search_history ORDER BY query,mode"),
            ("user_search_history", "SELECT * FROM user_search_history ORDER BY signature"),
        )}
    with readonly_database("search-history.sqlite3") as connection:
        journal = {table: query_hash(connection, statement) for table, statement in (
            ("events", "SELECT * FROM events ORDER BY receipt_id"),
            ("metadata", "SELECT * FROM metadata ORDER BY singleton"),
            ("schema", "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"),
            ("applicationId", "PRAGMA application_id"), ("version", "PRAGMA user_version"),
        )}
    return json_sha({"primary": primary, "journal": journal})


def drain_history(history, report, label, *, receipt_ids=(), closing=False):
    selected = list(dict.fromkeys(receipt_ids))
    require(len(selected) <= 128, "Benchmark history receipt batch exceeds 128")
    result = (history.close if closing else history.flush)(timeout=HISTORY_TIMEOUT)
    entry = {"label": label, "operation": "close" if closing else "flush",
             "timeoutSeconds": HISTORY_TIMEOUT, "result": result}
    report.setdefault("historyDrains", []).append(entry)
    status = history.status(receipt_ids=selected)
    entry["status"] = status
    require(result.get("drained") is True and result.get("countsKnown") is True
            and result.get("outcome") == "drained"
            and all(type(result.get(key)) is int and result[key] == 0 for key in ("pending", "failed", "durable_deferred"))
            and all(result.get(key) is False for key in ("inFlight", "in_flight"))
            and all(type(status.get(key)) is int and status[key] == 0 for key in ("pending", "failed"))
            and status.get("diagnostic") is None,
            f"{label}: history did not drain cleanly within the bounded wait")
    if closing:
        require(result.get("projectorStopped") is True and result.get("admissionClosed") is True,
                f"{label}: history close did not stop the projector and close admission")
    receipts = status.get("receipts", [])
    require([receipt.get("receiptId") for receipt in receipts] == selected
            and all(receipt.get("state") == "committed" and receipt.get("durable") is True
                    and receipt.get("error") is None for receipt in receipts),
            f"{label}: history receipts are missing, changed, or not durably committed")
    return entry


def vector_path(value):
    path = Path(value)
    require(path.is_absolute() and ".." not in path.parts and
            any(path.is_relative_to(root) for root in (QA_DATA, PERSONAL_DATA)),
            "Vector path is outside the two permitted owned data roots")
    resolved = path.resolve()
    require(any(resolved.is_relative_to(root) for root in (QA_DATA, PERSONAL_DATA)),
            "Vector path redirects outside owned data roots")
    return resolved


def vector_stat(path):
    stat = path.stat()
    return {"size": stat.st_size, "mtimeNs": stat.st_mtime_ns,
            "device": stat.st_dev, "inode": stat.st_ino}


def pure_folder(value):
    windows = PureWindowsPath(value)
    folder = windows if windows.drive or value.startswith("\\") else PurePosixPath(value)
    require(folder.is_absolute() and ".." not in folder.parts, "Invalid indexed folder")
    return folder


def fixture(label, filters, ids):
    return {"label": label, "filters": filters, "ids": frozenset(ids)}


def derive_fixtures(state, count):
    catalog = {row["id"]: row for row in state["files"]}
    roots = {row["id"]: pure_folder(row["root_path"]) for row in state["libraries"]}
    folders = defaultdict(set)
    combinations = defaultdict(list)
    for row in catalog.values():
        folders[(row["library_id"], row["parent_path"])].add(row["id"])
        if row["ucs_catid"] and row["channels"] and row["duration_ms"] is not None:
            if 1 <= row["channels"] <= 64 and row["duration_ms"] >= 0:
                combinations[(row["library_id"], row["ucs_catid"], row["channels"])].append(row)
    subtrees = defaultdict(set)
    for (library, text), ids in folders.items():
        folder = pure_folder(text)
        root = roots[library]
        if folder.is_relative_to(root):
            for ancestor in (folder, *folder.parents):
                if ancestor == root:
                    break
                subtrees[(library, str(ancestor))].update(ids)
    path_fixtures = []
    for (library, path), ids in sorted(subtrees.items(), key=lambda item: (-len(item[1]), item[0])):
        if 2 * PAGE_SIZE < len(ids) <= 10000 and len(ids) < len(catalog):
            path_fixtures.append(fixture(f"path-{len(path_fixtures):02}",
                                         {"libraryId": library, "pathPrefix": path}, ids))
            if len(path_fixtures) == count:
                break
    combination_fixtures = []
    for (library, ucs, channels), rows in sorted(combinations.items(), key=lambda item: (-len(item[1]), item[0])):
        durations = sorted(row["duration_ms"] for row in rows)
        if len(durations) < 4 or durations[0] == durations[-1]:
            continue
        minimum = durations[len(durations) // 4] / 1000
        maximum = durations[3 * len(durations) // 4] / 1000
        ids = {row["id"] for row in rows if minimum * 1000 <= row["duration_ms"] <= maximum * 1000}
        if not 1 < len(ids) < len(rows):
            continue
        combination_fixtures.append(fixture(
            f"combination-{len(combination_fixtures):02}",
            {"libraryId": library, "ucs": ucs, "channels": channels,
             "minDuration": minimum, "maxDuration": maximum}, ids))
        if len(combination_fixtures) == count:
            break
    require(path_fixtures and combination_fixtures, "No meaningful read-only filter fixtures")
    refinements = []
    for parent in path_fixtures:
        for child in combination_fixtures:
            intersection = parent["ids"] & child["ids"]
            if 1 < len(intersection) < len(parent["ids"]) and child["ids"] - parent["ids"]:
                refinements.append((parent, child))
                break
    empty_pairs = [(parent, child) for parent in path_fixtures for child in path_fixtures
                   if parent["ids"].isdisjoint(child["ids"])]
    require(refinements and empty_pairs, "QA must provide strict nonempty and disjoint refinement witnesses")
    return catalog, path_fixtures, combination_fixtures, refinements, empty_pairs


def derive_keyword_refinements(catalog, paths):
    cache = {}
    refinements = []
    excluded = {"wav", "aif", "flac", "mono", "stereo", "boom", "library"}
    with readonly_database() as connection:
        for parent in paths:
            file_ids = sorted(parent["ids"])
            anchors = [file_ids[position] for position in (0, len(file_ids) // 3, 2 * len(file_ids) // 3, -1)]
            tokens = sorted({token.lower() for file_id in anchors
                             for token in re.findall(r"[A-Za-z]{3,}", catalog[file_id]["file_name"])} - excluded)
            for query in tokens[:20]:
                if query not in cache:
                    expression = '"' + query + '"*'
                    detail_ids = {row[0] for row in connection.execute(
                        "SELECT rowid FROM detail_fts WHERE detail_fts MATCH ?", (expression,))}
                    fallback_ids = {row[0] for row in connection.execute(
                        "SELECT a.id FROM audio_files_fts JOIN audio_files a ON a.id=audio_files_fts.rowid "
                        "LEFT JOIN audio_details d ON d.file_id=a.id "
                        "WHERE d.file_id IS NULL AND audio_files_fts MATCH ?", (expression,))}
                    cache[query] = (detail_ids | fallback_ids) & catalog.keys()
                global_ids = cache[query]
                expected = parent["ids"] & global_ids
                if 1 < len(expected) < len(parent["ids"]) and global_ids - parent["ids"]:
                    refinements.append((parent, query, frozenset(global_ids)))
                    break
    require(refinements, "QA needs a keyword with both in-parent and outside-parent matches")
    return refinements


@contextmanager
def platform_import_guard():
    require(os.name == "nt", "This isolated benchmark is Windows-only")
    major, minor, build = sys.getwindowsversion().platform_version
    with patch("platform._syscmd_ver", return_value=("Windows", str(major), f"{major}.{minor}.{build}")):
        yield


@contextmanager
def safety_guards(stats_before, counters):
    with platform_import_guard():
        import numpy as np
        from sfx_model_kit.desktop_service import DesktopService
        from sfx_model_kit.runtime import ClapRuntime
        from sfx_model_kit.vector_search import VectorSearchCache

    original_memmap = np.memmap
    original_load = VectorSearchCache._load

    def forbidden(*args, **kwargs):
        counters["blockedCalls"] += 1
        raise RuntimeError("Benchmark forbids source file_path, embed_audio and all model inference")

    def pinned_path(value):
        path = vector_path(value)
        require(str(path) in stats_before, "Unproven vector artifact requested")
        require(vector_stat(path) == stats_before[str(path)], "Vector artifact changed during benchmark")
        return path

    def guarded_memmap(filename, dtype="uint8", mode="r+", *args, **kwargs):
        require(mode == "r", "Vector memory maps must be read-only")
        counters["readOnlyMemmaps"] += 1
        return original_memmap(pinned_path(filename), dtype, mode, *args, **kwargs)

    def guarded_load(cache, connection, generation):
        pinned_path(generation["matrix_path"])
        return original_load(cache, connection, generation)

    with ExitStack() as stack:
        stack.enter_context(database_guards())
        stack.enter_context(patch.object(np, "memmap", guarded_memmap))
        stack.enter_context(patch.object(VectorSearchCache, "_load", guarded_load))
        for owner, attribute in ((DesktopService, "file_path"), (DesktopService, "models"),
                                 (ClapRuntime, "embed_audio"), (ClapRuntime, "embed_text")):
            stack.enter_context(patch.object(owner, attribute, forbidden))
        yield


def prove_references(state, catalog, count):
    import numpy as np

    generations = {row["id"]: row for row in state["generations"]}
    matches = defaultdict(list)
    for generation_id, position, file_id in state["mappings"]:
        generation = generations[generation_id]
        require(0 <= position < generation["row_count"], "Active mapping has an out-of-bounds vector row")
        if file_id in catalog:
            matches[file_id].append((generation, position))
    file_ids = sorted(matches)
    require(len(file_ids) >= count, "Too few active available reference IDs")
    chosen = [file_ids[index * len(file_ids) // count] for index in range(count)]
    proofs = []
    for file_id in chosen:
        newest = max(generation["activated_at"] for generation, position in matches[file_id])
        latest = [(generation, position) for generation, position in matches[file_id]
                  if generation["activated_at"] == newest]
        require(len(latest) == 1, "Ambiguous latest active generation for a reference ID")
        generation, position = latest[0]
        matrix = np.memmap(generation["matrix_path"], dtype="<f4", mode="r",
                           shape=(generation["row_count"], generation["dimension"]))
        try:
            embedding = matrix[position].copy()
        finally:
            del matrix
        norm = float(np.linalg.norm(embedding))
        require(np.isfinite(embedding).all() and 0.98 < norm < 1.02,
                f"Reference {file_id} is not a finite normalized active vector")
        proofs.append({"referenceId": file_id, "generationId": generation["id"],
                       "rowIndex": position, "available": True, "state": "active",
                       "dimension": generation["dimension"], "embeddingSpaceId": generation["embedding_space_id"],
                       "activatedAt": newest, "norm": norm,
                       "vectorSha256": hashlib.sha256(embedding.tobytes()).hexdigest()})
    return frozenset(file_ids), proofs


class ScopeBenchmark:
    def __init__(self, service, catalog, report):
        self.service = service
        self.catalog = catalog
        self.report = report
        self.repeats = {}

    def ordered(self, ids, sort):
        if sort == "duration":
            return sorted(ids, key=lambda file_id: (self.catalog[file_id]["duration_ms"] is None,
                                                    self.catalog[file_id]["duration_ms"] or 0, file_id))
        return sorted(ids, key=lambda file_id: (self.catalog[file_id]["file_name"].casefold(), file_id))

    def measure(self, family, kind, label, expected, *, parent_total=None, expected_order=None,
                expected_rows_sha=None, **params):
        import numpy as np

        sample = {"family": family, "kind": kind, "fixture": label, "params": params,
                  "assertionsPassed": False}
        self.report["samples"].append(sample)
        started = time.perf_counter()
        result = self.service.search(**params)
        wall_ms = (time.perf_counter() - started) * 1000
        snapshot = self.service.search_sessions.get(result["sessionId"])
        rows = snapshot.rows
        actual_ids = rows["id"].tolist()
        offset, limit = params.get("offset", 0), params.get("limit", PAGE_SIZE)
        page_ids = [item["id"] for item in result["results"]]
        top50 = [{key: item.get(key) for key in (
            "id", "fileName", "libraryId", "path", "ucsCatid", "durationMs", "channels",
            "score", "semanticScore", "keywordScore",
        )} for item in result["results"][:50]]
        sample.update({"wallMs": round(wall_ms, 3), "serviceMs": result["elapsedMs"],
                  "total": result["total"], "warning": result["warning"],
                  "scopeTotal": result["scopeTotal"], "withinResults": result["withinResults"],
                  "orderedRowsSha256": hashlib.sha256(rows.tobytes()).hexdigest(),
                  "orderedIdsSha256": json_sha(actual_ids), "pageIdsSha256": json_sha(page_ids),
                  "expectedSetSha256": json_sha(sorted(expected)), "expectedTotal": len(expected),
                  "top50": top50})
        self.report.setdefault("snapshotRowDtype", rows.dtype.descr)
        require(set(actual_ids) == set(expected) and len(actual_ids) == len(expected),
                f"{label}: full snapshot membership differs from independent oracle")
        require(result["total"] == len(expected) and result["totalIsExact"] is True,
                f"{label}: count is not exact")
        require(page_ids == actual_ids[offset:offset + limit], f"{label}: page differs from snapshot slice")
        require(result["hasMore"] == (offset + len(page_ids) < len(expected)), f"{label}: wrong hasMore")
        require(result["warning"] is None, f"{label}: unexpected warning: {result['warning']}")
        require(result["withinResults"] is (parent_total is not None) and result["scopeTotal"] == parent_total,
                f"{label}: incorrect refinement scope metadata")
        require(not rows.flags.writeable, f"{label}: mutable snapshot")
        if expected_rows_sha is not None:
            require(sample["orderedRowsSha256"] == expected_rows_sha, f"{label}: frozen snapshot rows changed")
        if expected_order is not None:
            require(actual_ids == expected_order, f"{label}: full ordered IDs differ from independent oracle")
            sample["expectedOrderedIdsSha256"] = json_sha(expected_order)
        for item, row in zip(result["results"], rows[offset:offset + limit], strict=True):
            record = self.catalog[item["id"]]
            for output, field in (("fileName", "file_name"), ("libraryId", "library_id"),
                                  ("durationMs", "duration_ms"), ("channels", "channels")):
                require(item[output] == record[field], f"{label}: hydrated filter metadata changed")
            require(item["ucsCatid"] == (record["ucs_catid"] or ""), f"{label}: hydrated UCS changed")
            for output, field in (("score", "score"), ("keywordScore", "keyword"), ("semanticScore", "semantic")):
                expected_score = float(row[field]) if math.isfinite(row[field]) else None
                require(item[output] == expected_score, f"{label}: hydration changed a score")
        if params.get("reference_id") is not None:
            scores = rows["semantic"]
            require(np.isfinite(scores).all() and np.isfinite(rows["score"]).all(), "Nonfinite reference scores")
            if params.get("sort", "relevance") == "relevance":
                require(np.all(scores[:-1] >= scores[1:]), "Reference scores are not descending")
                ties = scores[:-1] == scores[1:]
                require(np.all(rows["id"][:-1][ties] < rows["id"][1:][ties]), "Reference tie order is unstable")
        repeat_key = (family, label, offset, limit)
        signature = (sample["orderedRowsSha256"], top50)
        require(self.repeats.get(repeat_key, signature) == signature, f"{label}: repeat SHA/Top50 changed")
        self.repeats[repeat_key] = signature
        sample["assertionsPassed"] = True
        return result

    def rejected(self, label, kind, message_fragment, **params):
        started = time.perf_counter()
        sample = {"family": "scope-rejection", "kind": kind, "fixture": label,
                  "params": params, "orderedRowsSha256": None, "top50": [],
                  "expectedRejection": True, "assertionsPassed": False}
        self.report["samples"].append(sample)
        try:
            self.service.search(**params)
        except ValueError as error:
            sample.update(wallMs=round((time.perf_counter() - started) * 1000, 3), error=str(error))
            require(message_fragment in str(error), f"{label}: rejected for the wrong reason")
            sample["assertionsPassed"] = True
        else:
            raise AssertionError(f"{label}: invalid scope unexpectedly returned results")


def exercise(service, catalog, fixtures, vector_ids, proofs, report, count):
    paths, combinations, refinements, empty_pairs, keyword_refinements = fixtures
    bench = ScopeBenchmark(service, catalog, report)
    for family, pool in (("path-filter", paths), ("combined-filter", combinations)):
        for attempt in range(count + 1):
            selected = pool[max(0, attempt - 1) % len(pool)]
            sort = "name" if family == "path-filter" else "duration"
            kind = "warm" if attempt else ("service-first-call-after-preflight" if family == "path-filter" else "first-use-primer")
            bench.measure(family, kind, selected["label"], selected["ids"],
                          expected_order=bench.ordered(selected["ids"], sort),
                          filters=selected["filters"], sort=sort)
    require(not service.matrices and not service.vector_cache.mappings, "Reference cache is not cold")
    reference_receipts = []
    for attempt in range(count + 1):
        position = max(0, attempt - 1)
        proof = proofs[position % len(proofs)]
        selected = None
        if position % 3:
            pool = paths if position % 3 == 1 else combinations
            selected = pool[position % len(pool)]
        allowed = vector_ids if selected is None else vector_ids & selected["ids"]
        expected = allowed - {proof["referenceId"]}
        require(expected, "Reference filter must contain active non-reference candidates")
        label = f"reference-{position:02}"
        result = bench.measure("existing-vector-reference", "warm" if attempt else "vector-cache-cold-after-proof",
                       label, expected, reference_id=proof["referenceId"], mode="audio",
                       filters={} if selected is None else selected["filters"])
        receipt = result.get("historyReceipt")
        require(isinstance(receipt, dict) and receipt.get("durable") is True,
                "Reference search must return a durable history receipt")
        report["samples"][-1]["historyReceipt"] = dict(receipt)
        reference_receipts.append(receipt["receiptId"])
        if len(reference_receipts) == 128:
            drain_history(service.history, report, f"reference-batch-{attempt}", receipt_ids=reference_receipts)
            reference_receipts.clear()
    drain_history(service.history, report, "before-scopes", receipt_ids=reference_receipts)
    history_before = history_hash()
    report["scopeAndPagingHistorySha256Before"] = history_before
    for empty, pool in ((False, refinements), (True, empty_pairs)):
        for attempt in range(count + 1):
            parent, child = pool[max(0, attempt - 1) % len(pool)]
            parent_result = bench.measure(
                "fixture-setup", "excluded", parent["label"], parent["ids"],
                expected_order=bench.ordered(parent["ids"], "name"),
                filters=parent["filters"], sort="name", limit=1)
            expected = parent["ids"] & child["ids"]
            visible_ids = {item["id"] for item in parent_result["results"]}
            require(not expected if empty else expected - visible_ids, "Refinement needs a beyond-first-page witness")
            require(child["ids"] - parent["ids"], "Refinement needs global matches outside the parent")
            bench.measure("within-session-empty" if empty else "within-session-refine",
                          "warm" if attempt else "first-use-primer", parent["label"] + "/" + child["label"],
                          expected, parent_total=len(parent["ids"]),
                          expected_order=bench.ordered(expected, "duration"),
                          within_session=parent_result["sessionId"], filters=child["filters"], sort="duration")
            report["samples"][-1]["scopeWitnesses"] = {
                "outsideParentMatchesExcluded": len(child["ids"] - parent["ids"]),
                "beyondFirstPageMatchesIncluded": len(expected - visible_ids),
            }
    for attempt in range(count + 1):
        parent, query, global_ids = keyword_refinements[max(0, attempt - 1) % len(keyword_refinements)]
        parent_result = bench.measure(
            "fixture-setup", "excluded", parent["label"], parent["ids"],
            expected_order=bench.ordered(parent["ids"], "name"),
            filters=parent["filters"], sort="name", limit=1)
        expected = parent["ids"] & global_ids
        visible_ids = {item["id"] for item in parent_result["results"]}
        require(expected - visible_ids and global_ids - parent["ids"], "Missing strict keyword scope witnesses")
        bench.measure("within-session-keyword-refine", "warm" if attempt else "first-use-primer",
                      parent["label"] + "/keyword-" + query, expected,
                      parent_total=len(parent["ids"]), expected_order=bench.ordered(expected, "duration"),
                      query=query, mode="keyword", within_session=parent_result["sessionId"], sort="duration")
        report["samples"][-1]["scopeWitnesses"] = {
            "outsideParentMatchesExcluded": len(global_ids - parent["ids"]),
            "beyondFirstPageMatchesIncluded": len(expected - visible_ids),
        }
    selected = paths[0]
    expected_order = bench.ordered(selected["ids"], "name")
    parent = bench.measure("fixture-setup", "excluded", "pagination-parent", selected["ids"],
                           expected_order=expected_order, filters=selected["filters"], sort="name")
    token = parent["sessionId"]
    frozen_sha = hashlib.sha256(service.search_sessions.get(token).rows.tobytes()).hexdigest()

    def no_research(*args, **kwargs):
        raise AssertionError("Snapshot paging/invalid scopes must not rerun filters, vectors or history writes")

    with ExitStack() as stack:
        for owner, attribute in ((service, "_filters"), (service, "_semantic"),
                                 (service.organization, "record_search")):
            stack.enter_context(patch.object(owner, attribute, no_research))
        bench.measure("snapshot-pagination", "first-use-primer", "stable-pages", selected["ids"],
                      expected_order=expected_order, expected_rows_sha=frozen_sha, session_id=token, offset=0)
        offsets = list(range(0, len(expected_order), PAGE_SIZE))
        collected = []
        for offset in offsets:
            page = bench.measure("snapshot-pagination", "warm", "stable-pages", selected["ids"],
                                 expected_order=expected_order, expected_rows_sha=frozen_sha,
                                 session_id=token, offset=offset)
            collected.extend(item["id"] for item in page["results"])
        require(collected == expected_order and len(set(collected)) == len(expected_order),
                "Pagination sweep lost, duplicated or reordered IDs")
        extra_offsets = [0, PAGE_SIZE, (len(expected_order) - 1) // PAGE_SIZE * PAGE_SIZE,
                         len(expected_order), len(expected_order) + PAGE_SIZE]
        for attempt in range(max(len(extra_offsets), count - len(offsets))):
            bench.measure("snapshot-pagination", "warm", "stable-pages", selected["ids"],
                          expected_order=expected_order, expected_rows_sha=frozen_sha, session_id=token,
                          offset=extra_offsets[attempt % len(extra_offsets)])
        for attempt in range(count):
            bench.rejected("conflicting-page", "warm", "分页", session_id=token, query="scope conflict")
        service.search_sessions.snapshots[token] = replace(service.search_sessions.get(token), expires_at=0.0)
        for attempt in range(count):
            for label, scope in (("expired", token), ("missing", "r2-deliberately-missing-scope")):
                bench.rejected(label + "-refine", "warm", "快照", within_session=scope)
                bench.rejected(label + "-page", "warm", "快照", session_id=scope)
    drain_history(service.history, report, "after-scopes")
    report["scopeAndPagingHistorySha256After"] = history_hash()
    report["scopeAndPagingHistoryUnchanged"] = history_before == report["scopeAndPagingHistorySha256After"]
    require(report["scopeAndPagingHistoryUnchanged"], "Refinement/pagination/invalid scopes wrote history")
    report["paginationSweep"] = {"rows": len(collected), "pages": len(offsets),
                                 "orderedIdsSha256": json_sha(collected), "noDuplicatesOrOmissions": True}


def summarize(samples):
    groups = defaultdict(list)
    for sample in samples:
        if "wallMs" in sample:
            groups[(sample["family"], sample["kind"])].append(sample["wallMs"])
    summary = []
    for (family, kind), values in sorted(groups.items()):
        ordered = sorted(values)
        position = (len(ordered) - 1) * 0.95
        lower = math.floor(position)
        p95 = ordered[lower] + (ordered[math.ceil(position)] - ordered[lower]) * (position - lower)
        summary.append({"family": family, "kind": kind, "samples": len(values),
                        "medianMs": round(median(values), 3), "p95Ms": round(p95, 3), "maxMs": max(values)})
    return summary


def install_write_guard():
    def audit(event, arguments):
        if event == "open":
            filename, mode, flags = arguments
            if not isinstance(filename, (str, bytes, os.PathLike)):
                return
            if os.fsdecode(filename).casefold() == os.devnull.casefold():
                return
            path = Path(os.fsdecode(filename))
            writing = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            if writing:
                require(any(path.absolute().is_relative_to(root) for root in (QA_DATA, PROJECT / "reports")),
                        f"Benchmark refuses file writes outside QA data/reports (including C:): {path}")
            require(path.drive.casefold() not in ("d:", "z:") and path.suffix.lower() not in (
                ".wav", ".bwf", ".aif", ".aiff", ".flac", ".ogg", ".opus", ".mp3", ".aac", ".m4a", ".wma"),
                "Benchmark refuses original-drive/source-audio file access")
        elif event == "os.mkdir":
            path = Path(os.fsdecode(arguments[0])).absolute()
            require(path.is_relative_to(QA_DATA), "Benchmark refuses directory creation outside QA data")
        elif event in ("subprocess.Popen", "os.system", "os.posix_spawn"):
            raise AssertionError("Benchmark must not launch processes")
    sys.addaudithook(audit)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="r2-scopes", help="Label stored verbatim in the timestamped JSON")
    parser.add_argument("--samples", type=int, default=20, help="Warm samples per family; minimum 20")
    parser.add_argument("--qa-data", type=Path, default=QA_DATA, help="Safety-checked; only the fixed QA_DATA is accepted")
    arguments = parser.parse_args()
    require(arguments.samples >= 20, "At least 20 warm samples per family are required")
    validate_layout(arguments.qa_data)
    install_write_guard()
    started_at = datetime.now(timezone.utc)
    destination = PROJECT / "reports" / f"search-scopes-{started_at:%Y-%m-%d-%H%M%S-%f}-{os.getpid()}.json"
    report = {"label": arguments.label, "startedAt": started_at.isoformat(), "method": METHOD,
              "qaData": str(QA_DATA), "modelRoot": str(MODEL_ROOT), "python": sys.version,
              "requestedWarmSamples": arguments.samples, "pageSize": PAGE_SIZE,
              "threadEnvironment": {name: os.environ.get(name) for name in (
                  "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
              "sourceHashesBefore": source_hashes(), "samples": [], "passed": False,
              "guards": {"blockedCalls": 0, "readOnlyMemmaps": 0}}
    stats_before = {}
    service = None
    sys.path.insert(0, str(PROJECT / "src"))
    try:
        state = catalog_state()
        report["catalogInputSha256Before"] = json_sha(state)
        report["catalogSchema6"] = state["schema6"]
        report["keywordInputsSha256Before"] = state["keywordInputsSha256"]
        require(state["generations"], "QA has no active vector generations")
        for generation in state["generations"]:
            require(generation["embedding_space_id"] == "clap-lora-v3" and generation["dimension"] == 512,
                    "Incompatible active vector generation")
            path = vector_path(generation["matrix_path"])
            stats_before[str(path)] = vector_stat(path)
            require(generation["row_count"] > 0 and stats_before[str(path)]["size"] == generation["row_count"] * 512 * 4,
                    "Active vector generation size is invalid")
        catalog, paths, combinations, refinements, empty_pairs = derive_fixtures(state, arguments.samples)
        keyword_refinements = derive_keyword_refinements(catalog, paths)
        report["fixtures"] = {"path": [{key: value for key, value in entry.items() if key != "ids"} |
                                      {"expectedTotal": len(entry["ids"]), "expectedSetSha256": json_sha(sorted(entry["ids"]))}
                                      for entry in paths],
                              "combination": [{key: value for key, value in entry.items() if key != "ids"} |
                                              {"expectedTotal": len(entry["ids"]), "expectedSetSha256": json_sha(sorted(entry["ids"]))}
                                              for entry in combinations],
                              "nonemptyRefinementPairs": len(refinements), "emptyRefinementPairs": len(empty_pairs),
                              "keywordRefinements": [{"parent": parent["label"], "query": query,
                                                      "globalMatches": len(ids), "expectedTotal": len(parent["ids"] & ids)}
                                                     for parent, query, ids in keyword_refinements],
                              "selection": "Deterministic count-descending/key-ascending groups; repetitions cycle if fewer fixtures than samples"}
        with safety_guards(stats_before, report["guards"]):
            from sfx_model_kit.desktop_service import DesktopService

            vector_ids, proofs = prove_references(state, catalog, arguments.samples)
            report["referenceProofs"] = proofs
            report["counts"] = {"availableFiles": len(catalog), "activeAvailableVectorFiles": len(vector_ids)}
            with readonly_database() as connection:
                require_idle_jobs(connection)
            started = time.perf_counter()
            service = DesktopService(QA_DATA, MODEL_ROOT)
            report["setupMs"] = round((time.perf_counter() - started) * 1000, 3)
            try:
                drain_history(service.history, report, "after-initialization")
                exercise(service, catalog, (paths, combinations, refinements, empty_pairs, keyword_refinements),
                         vector_ids, proofs, report, arguments.samples)
                require(service.runtime is None and service.translator is None and service.ucs is None,
                        "Unexpected model initialization")
                require(report["guards"]["blockedCalls"] == 0, "A forbidden source/model fallback was attempted")
            finally:
                try:
                    drain_history(service.history, report, "close", closing=True)
                finally:
                    service.close()
                    service = None
        report["passed"] = True
    except BaseException as error:
        report["error"] = {"type": type(error).__name__, "message": str(error), "traceback": traceback.format_exc()}
    finally:
        for key, operation in (
            ("sourceHashesAfter", source_hashes),
            ("catalogInputSha256After", lambda: json_sha(catalog_state())),
            ("vectorStatsAfter", lambda: {str(path): vector_stat(vector_path(path)) for path in stats_before}),
        ):
            try:
                report[key] = operation()
            except BaseException as error:
                report.setdefault("finalizationErrors", []).append({"check": key, "message": str(error)})
                report["passed"] = False
        report["vectorStatsBefore"] = stats_before
        report["sourcesUnchanged"] = report["sourceHashesBefore"] == report.get("sourceHashesAfter")
        report["catalogInputsUnchanged"] = "catalogInputSha256Before" in report and report["catalogInputSha256Before"] == report.get("catalogInputSha256After")
        report["vectorStatsUnchanged"] = bool(stats_before) and stats_before == report.get("vectorStatsAfter")
        report["passed"] = report["passed"] and all(report[key] for key in (
            "sourcesUnchanged", "catalogInputsUnchanged", "vectorStatsUnchanged"))
        report["summary"] = summarize(report["samples"])
        required_families = ("path-filter", "combined-filter", "existing-vector-reference",
                             "within-session-refine", "within-session-empty", "within-session-keyword-refine",
                             "snapshot-pagination")
        report["warmCoverageComplete"] = all(sum(
            sample["family"] == family and sample["kind"] == "warm" and sample["assertionsPassed"]
            for sample in report["samples"]) >= arguments.samples for family in required_families)
        report["passed"] = report["passed"] and report["warmCoverageComplete"]
        report["finishedAt"] = datetime.now(timezone.utc).isoformat()
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False)
        print(str(destination), flush=True)
    if not report["passed"]:
        print("Scope benchmark failed or inputs drifted; inspect the JSON report", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

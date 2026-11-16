import sys

sys.dont_write_bytecode = True

import argparse
import copy
import csv
import hashlib
import json
import math
import os
import re
import sqlite3
import time
import uuid
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import numpy as np

from benchmark_search_scopes import drain_history, platform_import_guard, require_idle_jobs
from quality_source_snapshot import capture_sqlite_snapshot, plain_path


PROJECT = Path(__file__).resolve().parents[1]
QA_DATABASE = PROJECT / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data/app.sqlite3"
CORPUS = Path(__file__).with_name("search_quality_corpus.json")
FAMILIES = {"english-semantic", "chinese-hybrid", "boolean-keyword", "phrase-keyword", "natural-negation", "onomatopoeia", "indexed-reference", "gate-diagnostic"}
DIAGNOSTICS = ("warning", "query", "mode", "sort", "translatedQuery", "retrieval", "withinResults", "scopeTotal")
CORPUS_SHA256 = "5d14ff6f02f1fa663dd529d2dc31618b07d10898a8feda8f535078719de9060f"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


class IsolationGuard:
    def __init__(self, root, databases):
        self.root = plain_path(root)
        self.databases = {plain_path(path) for path in databases}
        self.active = True

    def writable(self, value):
        if isinstance(value, int):
            return
        path = plain_path(os.fsdecode(value))
        if not path.is_relative_to(self.root):
            raise PermissionError("Quality collection writes must stay in its scratch directory")

    def connect(self, original, target, *args, **kwargs):
        self("sqlite3.connect", (target,))
        if os.fsdecode(target).startswith("file:") and kwargs.get("uri", args[6] if len(args) > 6 else False) is not True:
            raise PermissionError("Owned SQLite URI requires explicit uri=True")
        connection = original(target, *args, **kwargs)
        connection.set_authorizer(lambda operation, *_: sqlite3.SQLITE_DENY if operation in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK)
        return connection

    def __call__(self, event, arguments):
        if not self.active:
            return
        if event.startswith(("subprocess.", "socket.", "os.startfile")) or event in ("os.system", "os.fork", "os.forkpty", "os.posix_spawn", "os.exec", "os.spawn", "sqlite3.load_extension", "sqlite3.enable_load_extension"):
            raise PermissionError("Quality collection forbids processes, network and desktop control")
        if event == "sqlite3.connect":
            value = os.fsdecode(arguments[0])
            if value == ":memory:":
                return
            if value.startswith("file:"):
                parsed = urlsplit(value)
                query = parse_qs(parsed.query, keep_blank_values=True)
                if parsed.netloc or parsed.fragment or set(query) != {"mode"} or query["mode"] not in (["ro"], ["rw"]):
                    raise PermissionError("Only canonical owned SQLite URIs are allowed")
                value = unquote(parsed.path)
                if os.name == "nt" and re.match(r"^/[A-Za-z]:/", value):
                    value = value[1:]
            path = plain_path(value)
            if path not in self.databases:
                raise PermissionError("Only exact cloned databases are allowed")
            for suffix in ("-wal", "-shm", "-journal"):
                plain_path(str(path) + suffix)
        elif event == "open":
            path, mode, flags = arguments
            if (mode and any(character in mode for character in "wax+")) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                self.writable(path)
        elif event in ("os.link", "os.symlink"):
            raise PermissionError("Quality collection cannot create filesystem links")
        elif event == "os.rename":
            self.writable(arguments[0])
            self.writable(arguments[1])
        elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.utime", "os.truncate"):
            self.writable(arguments[0])


def load_corpus(path):
    require(sha256(path) == CORPUS_SHA256, "Fixed v1 corpus identity changed; update version and reviewed manifest rather than silently dropping cases")
    corpus = json.loads(Path(path).read_text(encoding="utf-8"))
    require(type(corpus.get("version")) is int and corpus["version"] == 1, "Unsupported corpus version")
    cases = corpus.get("cases")
    require(isinstance(cases, list) and 40 <= len(cases) <= 100, "Invalid corpus case count")
    identifiers = set()
    for case in cases:
        require(isinstance(case, dict) and set(case) <= {"id", "family", "mode", "query", "review", "referenceSlot", "retrievalPolicy"}, "Invalid case fields")
        identifier = case.get("id")
        require(isinstance(identifier, str) and re.fullmatch(r"[a-z0-9-]{1,64}", identifier) and identifier not in identifiers, "Invalid or duplicate case ID")
        identifiers.add(identifier)
        require(case.get("family") in FAMILIES and case.get("mode") in ("keyword", "semantic", "hybrid"), "Invalid case family or mode")
        required_mode = {"english-semantic": "semantic", "chinese-hybrid": "hybrid", "boolean-keyword": "keyword", "phrase-keyword": "keyword"}.get(case["family"])
        require(required_mode is None or case["mode"] == required_mode, "Case mode does not match its declared family")
        require(isinstance(case.get("review"), str) and 1 <= len(case["review"]) <= 1000, "Case needs human review guidance")
        require(isinstance(case.get("query"), str) and len(case["query"]) <= 1024, "Invalid case query")
        if "referenceSlot" in case:
            require(case["family"] == "indexed-reference" and case["mode"] == "hybrid" and case["query"] == "" and type(case["referenceSlot"]) is int and 0 <= case["referenceSlot"] <= 2, "Invalid reference case")
        else:
            require(bool(case["query"].strip()) and case["family"] != "indexed-reference", "Empty non-reference query")
        if "retrievalPolicy" in case:
            policy = case["retrievalPolicy"]
            require(isinstance(policy, dict) and type(policy.get("version")) is int and policy["version"] == 1 and policy.get("mode") in ("all", "auto", "manual"), "Invalid gate policy")
            expected = {"version", "mode", "threshold"} if policy["mode"] == "manual" else {"version", "mode"}
            require(set(policy) == expected, "Invalid gate fields")
            if policy["mode"] == "manual":
                require(type(policy["threshold"]) in (int, float) and math.isfinite(policy["threshold"]) and -1 <= policy["threshold"] <= 1, "Invalid gate threshold")
    counts = Counter(case["family"] for case in cases)
    require(set(counts) == FAMILIES and counts["english-semantic"] == counts["chinese-hybrid"] == 20, "Missing required corpus coverage")
    require({case["referenceSlot"] for case in cases if "referenceSlot" in case} == {0, 1, 2}, "Missing reference slots")
    return corpus


def result_evidence(service, response):
    snapshot = service.search_sessions.get(response["sessionId"])
    rows = snapshot.rows
    total = response["total"]
    require(type(total) is int and total >= 0 and total == len(rows) and response.get("totalIsExact") is True, "Snapshot total is inconsistent")
    require(rows.dtype.names == ("id", "score", "keyword", "semantic"), "Unknown snapshot row schema")
    require(len(np.unique(rows["id"])) == total and np.all(rows["id"] > 0) and np.isfinite(rows["score"]).all(), "Invalid full snapshot membership or scores")
    top = response["results"]
    require(len(top) == min(50, total) and response.get("hasMore") is (total > 50), "Incomplete Top50 response")
    for index, row in enumerate(top):
        require(type(row["id"]) is int and row["id"] == int(rows[index]["id"]), "Top50 differs from snapshot order")
        for public, private in (("score", "score"), ("keywordScore", "keyword"), ("semanticScore", "semantic")):
            value = float(rows[index][private])
            expected = None if math.isnan(value) else value
            require(row[public] == expected, "Top50 component scores differ from snapshot")
    json.dumps(top, allow_nan=False)
    return {"total": total, "top50": copy.deepcopy(top), "diagnostics": {field: copy.deepcopy(response.get(field)) for field in DIAGNOSTICS},
            "fullRankingSha256": hashlib.sha256(rows.tobytes(order="C")).hexdigest(), "rowSchema": rows.dtype.descr,
            "orderedIdsSha256": hashlib.sha256(rows["id"].astype("<i8").tobytes()).hexdigest(), "humanRelevance": "not_scored"}


def page_evidence(service, response, *, offset, token):
    rows = service.search_sessions.get(token).rows
    require(response.get("sessionId") == token and type(response.get("total")) is int and response["total"] == len(rows) and response.get("totalIsExact") is True, "Page snapshot identity changed")
    expected = rows[offset:offset + 50]
    require(len(response["results"]) == len(expected) and response.get("hasMore") is (offset + len(expected) < len(rows)), "Page length or continuation is wrong")
    for reference, row in zip(expected, response["results"]):
        require(type(row["id"]) is int and row["id"] == int(reference["id"]), "Page order changed")
        for public, private in (("score", "score"), ("keywordScore", "keyword"), ("semanticScore", "semantic")):
            score = float(reference[private])
            require(row[public] == (None if math.isnan(score) else score), "Page component scores changed")
    json.dumps(response["results"], allow_nan=False)
    return {"offset": offset, "total": len(rows), "totalIsExact": True, "hasMore": response["hasMore"], "rows": copy.deepcopy(response["results"])}


def verify_gate_subset(control, selected, diagnostics, mode):
    require(diagnostics.get("applied") is True and type(diagnostics.get("threshold")) in (int, float), "Gate did not expose an applied threshold")
    accepted = np.clip(control["semantic"], -1, 1) >= diagnostics["threshold"]
    if mode == "hybrid":
        accepted |= ~np.isnan(control["keyword"])
    expected = control[accepted]
    require(len(expected) == len(selected), "Gate retained incorrect full membership")
    require(all(np.array_equal(expected[field], selected[field], equal_nan=True) for field in control.dtype.names), "Gate changed retained order or component scores")
    return {"controlTotal": len(control), "retainedTotal": len(selected), "fullMembershipAndScoresExact": True,
            "controlRankingSha256": hashlib.sha256(control.tobytes()).hexdigest(),
            "scope": "Current documented raw-score retention contract, not an original-product threshold oracle or human relevance score"}


def worksheet_rows(case, evidence):
    output = []
    for rank, item in enumerate(evidence["top50"], 1):
        row = {"caseId": case["id"], "family": case["family"], "query": case["query"], "translatedQuery": evidence["diagnostics"].get("translatedQuery") or "",
               "review": case["review"], "rank": rank, "fileId": item["id"], "fileName": item.get("fileName", ""), "path": item.get("path", ""),
               "description": item.get("description", ""), "ucs": item.get("ucsCatid", ""), "score": item["score"],
               "keywordScore": item["keywordScore"], "semanticScore": item["semanticScore"], "relevance_0_3": "", "notes": ""}
        output.append({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value for key, value in row.items()})
    return output


def source_hashes():
    paths = list((PROJECT / "src/sfx_model_kit").glob("*.py"))
    paths.append(PROJECT / "src/sfx_model_kit/desktop_schema.sql")
    paths.extend((Path(__file__), CORPUS, Path(__file__).with_name("benchmark_search_scopes.py"), Path(__file__).with_name("quality_source_snapshot.py")))
    return {path.relative_to(PROJECT).as_posix(): sha256(path) for path in sorted(paths)}


def artifacts(connection):
    output = {}
    roots = [PROJECT / "portable/SFX Desk Personal/data", QA_DATABASE.parent]
    for (value,) in connection.execute("SELECT matrix_path FROM vector_generations WHERE state='active'"):
        path = plain_path(value)
        require(any(path.is_relative_to(root) for root in roots) and path.is_file(), "Only owned validated vector matrices are allowed")
        output[str(path)] = {"bytes": path.stat().st_size, "sha256": sha256(path)}
    require(bool(output), "Quality collection requires active owned vectors")
    return output


def database_state(path):
    for suffix in ("", "-wal", "-shm", "-journal"):
        plain_path(str(path) + suffix)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        require_idle_jobs(connection)
        counts = {"availableFiles": connection.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0],
                  "activeVectorFiles": connection.execute("SELECT count(DISTINCT v.file_id) FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1").fetchone()[0]}
        revisions = [list(row) for row in connection.execute("SELECT version,applied_at FROM schema_migrations ORDER BY version")]
        checksum = hashlib.sha256()
        for statement in ("SELECT * FROM audio_files ORDER BY id", "SELECT * FROM audio_details ORDER BY file_id", "SELECT * FROM vector_rows ORDER BY generation_id,row_index", "SELECT rowid,* FROM detail_fts ORDER BY rowid", "SELECT rowid,* FROM audio_files_fts ORDER BY rowid"):
            checksum.update(statement.encode("ascii"))
            for row in connection.execute(statement):
                checksum.update(json.dumps(list(row), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
        return {"counts": counts, "schemaMigrations": revisions, "catalogInputsSha256": checksum.hexdigest(), "vectors": artifacts(connection)}


def summarize_timings(cases):
    output = {}
    for family in sorted(FAMILIES):
        entries = [entry for entry in cases if entry["family"] == family and "queryMs" in entry]
        if not entries:
            continue
        values = [entry["queryMs"] for entry in entries]
        output[family] = {"samples": len(values), "medianMs": float(np.median(values)), "p95Ms": float(np.percentile(values, 95)),
                          "firstCaseId": entries[0]["id"], "firstQueryMs": values[0], "subsequentSamples": len(values) - 1,
                          "subsequentMedianMs": float(np.median(values[1:])) if len(values) > 1 else None,
                          "subsequentP95Ms": float(np.percentile(values[1:], 95)) if len(values) > 1 else None,
                          "scope": "sequential corpus, shared caches across families; first family call is not OS-cold and followups are not independent cache-cold queries"}
    return output


def finalize_checks(report, checks):
    report["postflightErrors"] = []
    for name, check in checks.items():
        try:
            report[name] = check()
        except Exception as error:
            report[name] = False
            report["postflightErrors"].append({"check": name, "type": type(error).__name__, "message": str(error)})
    report["collectionComplete"] = bool(report["collectionComplete"] and all(report[name] is True for name in checks) and "finalizationError" not in report)


def write_artifacts(directory, report, corpus):
    directory = plain_path(directory)
    try:
        by_id = {case["id"]: case for case in corpus["cases"]}
        review_rows = [row for entry in report["cases"] if "evidence" in entry for row in worksheet_rows(by_id[entry["id"]], entry["evidence"])]
        if review_rows:
            temporary = plain_path(directory / "review.csv.part")
            with temporary.open("x", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(review_rows[0]))
                writer.writeheader()
                writer.writerows(review_rows)
            target = plain_path(directory / "review.csv")
            temporary.replace(target)
            report["worksheet"] = {"path": str(target), "rows": len(review_rows), "sha256": sha256(target), "humanRelevance": "not_scored"}
    except Exception as error:
        report["collectionComplete"] = False
        report["artifactError"] = {"type": type(error).__name__, "message": str(error)}
    path = plain_path(directory / "report.json")
    temporary = plain_path(directory / "report.json.part")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def main():
    parser = argparse.ArgumentParser(description="Collect unjudged fixed Top50 evidence on a new owned catalog clone; no GUI or source-audio decoding")
    parser.add_argument("--candidate", type=Path, required=True)
    arguments = parser.parse_args()
    candidate = plain_path(arguments.candidate)
    require(candidate.is_relative_to(PROJECT / "portable-candidates"), "Use an owned candidate")
    models = candidate / "resources/models"
    require(models.is_dir(), "Candidate models are missing")
    corpus = load_corpus(CORPUS)
    database = plain_path(QA_DATABASE)
    require(database.is_file(), "The exact existing owned QA catalog is required")
    directory = PROJECT / ".cache" / ("search-quality-" + uuid.uuid4().hex)
    plain_path(directory).mkdir()
    data = directory / "data"
    data.mkdir()
    os.environ.update(TEMP=str(directory), TMP=str(directory), PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    source_before = capture_sqlite_snapshot(database, data / "app.sqlite3")
    with closing(sqlite3.connect(data / "app.sqlite3")) as copied:
        require(copied.execute("PRAGMA quick_check").fetchall() == [("ok",)], "Owned copied SQLite snapshot failed integrity check")
    cloned_before = database_state(data / "app.sqlite3")
    model_hashes = {str(path.relative_to(models)): sha256(plain_path(path)) for path in sorted(models.rglob("*")) if path.is_file()}
    sources = source_hashes()
    report = {"version": 2, "collectionComplete": False, "humanRelevance": "not_scored", "qualityParityProven": False,
              "candidateModels": str(models), "corpusSha256": sha256(CORPUS), "sourceHashes": sources, "modelHashes": model_hashes,
              "inputBefore": source_before, "clonedInputBefore": cloned_before, "scratch": str(directory), "cases": [], "historyDrains": [], "desktopControlled": False,
              "bytecodeWritesDisabled": sys.dont_write_bytecode, "interpreterBytecodeFlag": sys.flags.dont_write_bytecode, "auxiliaryControls": [],
              "limits": "Current Python service, not packaged/native IPC timing. A new service after clone/hash verification is not OS-disk cold. Sequential corpus with actual local text/translation models and existing audio vectors; no original audio decoding, original-product comparison or human listening. Query timers exclude full snapshot proof and history drain. Python audit guards are not an OS/native-library sandbox."}
    guard = IsolationGuard(directory, {data / "app.sqlite3", data / "search-history.sqlite3"})
    service = None
    try:
        with platform_import_guard():
            from sfx_model_kit.desktop_service import DesktopService
            from sfx_model_kit.runtime import ClapRuntime
        original_connect = sqlite3.connect
        original_embed_text = ClapRuntime.embed_text
        text_requests = []

        def guarded_connect(*args, **kwargs):
            return guard.connect(original_connect, *args, **kwargs)

        def forbidden_audio(*args, **kwargs):
            raise PermissionError("This collection uses indexed reference vectors, never source audio")

        def traced_embed_text(runtime, texts):
            text_requests.append([texts] if isinstance(texts, str) else list(texts))
            return original_embed_text(runtime, texts)

        sys.addaudithook(guard)
        with patch.object(sqlite3, "connect", guarded_connect), patch.object(DesktopService, "file_path", forbidden_audio), patch.object(ClapRuntime, "embed_audio", forbidden_audio), patch.object(ClapRuntime, "embed_text", traced_embed_text):
            started = time.perf_counter()
            service = DesktopService(data, models)
            report["serviceInitializationMs"] = (time.perf_counter() - started) * 1000
            with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
                ids = [row[0] for row in connection.execute("SELECT DISTINCT v.file_id FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1 ORDER BY v.file_id")]
                require(len(ids) >= 3, "Need three distinct indexed references")
                references = [ids[0], ids[len(ids) // 2], ids[-1]]
                report["references"] = [dict(zip(("id", "fileName", "path"), connection.execute("SELECT id,file_name,path FROM audio_files WHERE id=?", (file_id,)).fetchone())) for file_id in references]
            drain_history(service.history, report, "startup")
            for case_index, case in enumerate(corpus["cases"]):
                params = {"query": case["query"], "mode": case["mode"], "limit": 50}
                if "referenceSlot" in case:
                    params["reference_id"] = references[case["referenceSlot"]]
                if "retrievalPolicy" in case:
                    params["retrieval_policy"] = case["retrievalPolicy"]
                entry = {"id": case["id"], "family": case["family"], "params": params, "review": case["review"], "status": "pending"}
                report["cases"].append(entry)
                control_rows = None
                if "retrievalPolicy" in case:
                    control_params = {key: value for key, value in params.items() if key != "retrieval_policy"}
                    control_response = service.search(**control_params)
                    require(not control_response.get("warning"), "Gate control unexpectedly degraded")
                    control_rows = service.search_sessions.get(control_response["sessionId"]).rows.copy()
                    report["auxiliaryControls"].append({"forCase": case["id"], "params": control_params, "evidence": result_evidence(service, control_response),
                                                        "timingScope": "Untimed same-query/mode/filter ungated control; warms shared caches before gate query"})
                    control_receipt = control_response.get("historyReceipt", {}).get("receiptId")
                    drain_history(service.history, report, case["id"] + "-control", receipt_ids=[control_receipt] if control_receipt else [])
                text_requests.clear()
                started = time.perf_counter()
                response = service.search(**params)
                entry["queryMs"] = (time.perf_counter() - started) * 1000
                entry["runtimeTextRequests"] = copy.deepcopy(text_requests)
                entry["runtimeTextRequestScope"] = "ClapRuntime.embed_text inputs, including cache hits; not an ONNX inference count"
                entry["evidence"] = result_evidence(service, response)
                if control_rows is not None:
                    entry["gateControlProof"] = verify_gate_subset(control_rows, service.search_sessions.get(response["sessionId"]).rows, response["retrieval"], params["mode"])
                started = time.perf_counter()
                page = service.search(session_id=response["sessionId"], offset=50, limit=50)
                entry["pageMs"] = (time.perf_counter() - started) * 1000
                entry["secondPage"] = page_evidence(service, page, offset=50, token=response["sessionId"])
                entry["status"] = "degraded" if response.get("warning") else "collected"
                receipt = response.get("historyReceipt", {}).get("receiptId")
                drain_history(service.history, report, case["id"], receipt_ids=[receipt] if receipt else [])
                print(json.dumps({"case": case_index + 1, "id": case["id"], "status": entry["status"], "total": response["total"], "queryMs": round(entry["queryMs"], 3)}, ensure_ascii=False), flush=True)
            drain_history(service.history, report, "final-close", closing=True)
            service.close()
            service = None
            report["collectionComplete"] = ([entry["id"] for entry in report["cases"]] == [case["id"] for case in corpus["cases"]]
                                            and all(entry["status"] == "collected" for entry in report["cases"]))
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)}
    finally:
        if service is not None:
            try:
                drain_history(service.history, report, "error-close", closing=True)
                service.close()
            except Exception as error:
                report["finalizationError"] = {"type": type(error).__name__, "message": str(error)}
            service = None
        guard.active = False
    def check_source():
        report["inputAfter"] = capture_sqlite_snapshot(database)
        return report["inputBefore"] == report["inputAfter"]

    def check_clone():
        report["clonedInputAfter"] = database_state(data / "app.sqlite3")
        return cloned_before == report["clonedInputAfter"]

    finalize_checks(report, {"inputsUnchanged": check_source, "clonedInputsUnchanged": check_clone,
                             "sourcesUnchanged": lambda: sources == source_hashes(),
                             "modelsUnchanged": lambda: model_hashes == {str(path.relative_to(models)): sha256(path) for path in sorted(models.rglob("*")) if path.is_file()}})
    report["familyTimings"] = summarize_timings(report["cases"])
    report_path = write_artifacts(directory, report, corpus)
    print(json.dumps({"report": str(report_path), "collectionComplete": report["collectionComplete"], "cases": len(report["cases"]), "error": report.get("error")}, ensure_ascii=False), flush=True)
    return 0 if report["collectionComplete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

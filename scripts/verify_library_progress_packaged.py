"""Verify a NEW frozen-worker candidate using an automatically isolated schema8 QA.

Run after sourcing scripts/dev-env.ps1:
python -B scripts/verify_library_progress_packaged.py --portable portable-candidates/NEW

Never accepts an existing profile or source directory. Never opens the desktop,
imports the development worker, installs dependencies or substitutes model stubs.
The parent must execute this against the newly packaged candidate, not old 1040.
The schema8 bootstrap uses the checkout's SQL; the frozen worker validates it.
Report/logs/synthetic sources are retained under a unique .cache directory.
"""

import argparse
from array import array
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import traceback
import uuid
import wave


PROJECT = Path(__file__).resolve().parents[1]
RPC_TIMEOUT = 120
SCAN_TIMEOUT = 600
WORKER_TIMEOUT = 900
SHUTDOWN_TIMEOUT = 30
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
FILE_COUNT = 3
METADATA_VERSION = "embedded-tags-v1"
SPACE = "clap-lora-v3"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def owned(path, parent):
    resolved = Path(path).resolve()
    boundary = Path(parent).resolve()
    if resolved == boundary or not resolved.is_relative_to(boundary):
        raise ValueError(f"Path escaped its owned boundary: {resolved}")
    return resolved


def validate_portable(path, project=PROJECT):
    project = Path(project).resolve()
    candidate_root = owned(project / "portable-candidates", project)
    portable = owned(path, candidate_root)
    if any("1040" in part.casefold() for part in portable.relative_to(candidate_root).parts):
        raise ValueError("Old 1040 candidate is explicitly forbidden; supply the new package")
    for relative in ("SFX Desk Personal.exe", "resources/worker/sfx-worker.exe", "resources/models/manifest.json"):
        target = owned(portable / relative, portable)
        if not target.is_file():
            raise ValueError(f"Candidate resource missing: {relative}")
    return portable


def make_qa(project=PROJECT):
    project = Path(project).resolve()
    if project.drive.upper() != "E:":
        raise ValueError("Packaged verification must stay on E:")
    cache = owned(project / ".cache", project)
    cache.mkdir(exist_ok=True)
    name = "library-progress-packaged-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
    qa = owned(cache / name, cache)
    qa.mkdir()
    for name in ("data", "audio", "temp", "home", "appdata", "localappdata"):
        (qa / name).mkdir()
    return qa


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            checksum.update(block)
    return checksum.hexdigest()


def read_json(path, limit=1024 * 1024):
    with Path(path).open("rb") as stream:
        payload = stream.read(limit + 1)
    require(len(payload) <= limit, f"Oversized JSON: {path}")
    return json.loads(payload.decode("utf-8"))


def package_identity(portable):
    resources = {
        "appSha256": "SFX Desk Personal.exe",
        "workerSha256": "resources/worker/sfx-worker.exe",
        "modelManifestSha256": "resources/models/manifest.json",
    }
    hashes = {name: digest(owned(portable / relative, portable)) for name, relative in resources.items()}
    model_root = owned(portable / "resources/models", portable)
    manifest = read_json(model_root / "manifest.json")
    require(manifest.get("embedding_space_id") == SPACE, "Wrong bundled embedding space")
    entries = manifest.get("files", [])
    require(isinstance(entries, list) and 0 < len(entries) <= 512, "Invalid model manifest files")
    declared = {}
    for entry in entries:
        relative, checksum = entry["relative_path"], entry["sha256"]
        target = owned(model_root / relative, model_root)
        require(target.is_file(), f"Bundled model resource missing: {relative}")
        require(isinstance(checksum, str) and len(checksum) == 64 and all(char in "0123456789abcdef" for char in checksum),
                "Invalid model SHA-256 in manifest")
        require(relative not in declared, "Duplicate manifest path")
        declared[relative] = checksum
    require({"onnx/quantized/clap_audio_encoder_f32.onnx", "onnx/quantized/ucs_classifier_f32.onnx"} <= declared.keys(),
            "Manifest must identify bundled CLAP and UCS")
    return {**hashes, "manifestDeclaredModelHashes": declared}


def seed_schema(qa, project=PROJECT):
    database = owned(qa / "data/app.sqlite3", qa)
    with database.open("xb"):
        pass
    hashes = {}
    with closing(sqlite3.connect(database)) as connection:
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            source = Path(project) / "src/sfx_model_kit" / name
            require(source.stat().st_size <= 1024 * 1024, "Unexpected schema size")
            sql = source.read_text(encoding="utf-8")
            hashes[name] = digest(source)
            connection.executescript(sql)
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
        require(versions == list(range(1, 9)), "Verifier requires exactly schema8")
        require(connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 0, "QA catalog is not empty")
        connection.commit()
    return hashes


def riff_chunk(name, payload):
    return name + struct.pack("<I", len(payload)) + payload + b"\0" * (len(payload) % 2)


def write_fixtures(qa):
    ixml_fields = {"description": "金属门关闭 轻响", "keywords": "龙鳞摩擦; metadataixmlprobe",
                   "vendor": "音频测试团队", "collection": "中文合成素材库"}
    info_fields = {"description": "雨滴落下 metadata infoprobe", "keywords": "瓷杯碰撞; metadatainfoprobe", "collection": "信息测试库"}
    bext_fields = {"description": "木板敲击 metadatabextprobe"}
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<ix:BwFXML xmlns:ix="urn:qa"><ix:User><ix:SoundMiner>'
           + "".join(f"<ix:{name}>{ixml_fields[field]}</ix:{name}>" for name, field in
                     (("description", "description"), ("KEYWORDS", "keywords"), ("LIBRARY", "collection"), ("MANUFACTURER", "vendor")))
           + "</ix:SoundMiner></ix:User></ix:BwFXML>").encode("utf-8")
    info = riff_chunk(b"LIST", b"INFO" + b"".join(
        riff_chunk(name, info_fields[field].encode("cp936") + b"\0")
        for name, field in ((b"ICMT", "description"), (b"IKEY", "keywords"), (b"IPRD", "collection"))))
    bext = riff_chunk(b"bext", bext_fields["description"].encode("utf-8").ljust(256, b"\0") + b"\0" * 346)
    specifications = [
        ("qa_ixml.wav", "extracted", ixml_fields, bext + info + riff_chunk(b"iXML", xml),
         {field: "WAV:iXML:BWFXML/USER/SOUNDMINER/" + tag for field, tag in
          (("description", "DESCRIPTION"), ("keywords", "KEYWORDS"), ("vendor", "MANUFACTURER"), ("collection", "LIBRARY"))},
         ["龙鳞摩擦", "metadataixmlprobe"]),
        ("qa_empty.wav", "empty", {}, b"", {}, []),
        ("qa_bad_xml.wav", "failed", {}, riff_chunk(b"iXML", b"<BWFXML><USER><DESCRIPTION>broken"), {}, []),
    ]
    fixtures = {}
    for position, (name, state, fields, tags, provenance, queries) in enumerate(specifications):
        samples = array("h", (round(3276 * math.sin(2 * math.pi * (330 + position * 110) * sample / 48000))
                             for sample in range(48000)))
        if sys.byteorder != "little":
            samples.byteswap()
        payload = b"WAVE" + riff_chunk(b"fmt ", struct.pack("<HHIIHH", 1, 1, 48000, 96000, 2, 16))
        payload += riff_chunk(b"data", samples.tobytes()) + tags
        path = owned(qa / "audio" / name, qa / "audio")
        with path.open("xb") as stream:
            stream.write(b"RIFF" + struct.pack("<I", len(payload)) + payload)
        with wave.open(str(path), "rb") as stream:
            require((stream.getframerate(), stream.getnframes(), stream.getnchannels(), stream.getsampwidth()) == (48000, 48000, 1, 2),
                    "Synthetic PCM header invalid")
            require(len(stream.readframes(48000)) == 96000, "Synthetic PCM truncated")
        fixtures[name] = {"path": str(path), "state": state, "fields": fields, "provenance": provenance, "queries": queries}
    return fixtures


def source_hashes(qa, fixtures):
    result = {}
    require({path.name for path in (qa / "audio").iterdir()} == set(fixtures), "Synthetic source file set changed")
    for name, fixture in fixtures.items():
        path = owned(fixture["path"], qa / "audio")
        details = path.stat()
        result[name] = {"sha256": digest(path), "size": details.st_size, "mtimeNs": details.st_mtime_ns}
    return result


def worker_environment(portable, qa):
    environment = dict(os.environ)
    environment.update(PYTHONPATH="", PYTHONHOME="", PYTHONDONTWRITEBYTECODE="1",
                       SFX_MODEL_ROOT=str(portable / "resources/models"),
                       SFX_FFMPEG=str(portable / "resources/models/tools/ffmpeg/ffmpeg.exe"),
                       TEMP=str(qa / "temp"), TMP=str(qa / "temp"),
                       HOME=str(qa / "home"), USERPROFILE=str(qa / "home"),
                       APPDATA=str(qa / "appdata"), LOCALAPPDATA=str(qa / "localappdata"),
                       HF_HOME=str(qa / "home/huggingface"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                       XDG_CACHE_HOME=str(qa / "temp"), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    return environment


class FrozenWorker:
    def __init__(self, portable, qa, label):
        self.portable, self.qa, self.label = portable, qa, label
        self.evidence = {"label": label, "cleanExit": False, "forcedTermination": False, "rpc": []}
        self.output = queue.Queue(maxsize=2)
        self.stopped = threading.Event()
        self.expired = threading.Event()
        self.request_id = 0

    def __enter__(self):
        self.log = (self.qa / (self.label + ".worker.log")).open("xb")
        try:
            self.process = subprocess.Popen(
                [str(self.portable / "resources/worker/sfx-worker.exe"), "--data", str(self.qa / "data"),
                 "--models", str(self.portable / "resources/models")],
                cwd=self.qa, env=worker_environment(self.portable, self.qa), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=self.log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except BaseException:
            self.log.close()
            raise
        self.reader = threading.Thread(target=self._receive, name="packaged-qa-rpc", daemon=True)
        self.reader.start()
        self.watchdog = threading.Timer(WORKER_TIMEOUT, self._expire)
        self.watchdog.daemon = True
        self.watchdog.start()
        return self

    def _expire(self):
        self.expired.set()
        self._kill()

    def _kill(self):
        if self.process.poll() is None:
            self.evidence["forcedTermination"] = True
            try:
                self.process.kill()
            except ProcessLookupError:
                pass

    def _receive(self):
        while not self.stopped.is_set():
            try:
                line = self.process.stdout.readline(MAX_RESPONSE_BYTES + 1)
                if not line:
                    raise EOFError("Frozen worker exited before replying")
                if len(line) > MAX_RESPONSE_BYTES or not line.endswith(b"\n"):
                    raise ValueError("Frozen response exceeds limit or lacks newline")
                item = line
            except BaseException as error:
                item = error
            while not self.stopped.is_set():
                try:
                    self.output.put(item, timeout=.1)
                    break
                except queue.Full:
                    continue
            if isinstance(item, BaseException):
                return

    def request(self, method, params=None):
        require(not self.expired.is_set(), "Frozen worker deadline expired")
        self.request_id += 1
        require(self.request_id <= 4096, "RPC request count limit exceeded")
        identifier = str(self.request_id)
        payload = json.dumps({"version": 1, "id": identifier, "method": method, "params": params or {}},
                             ensure_ascii=False).encode("utf-8") + b"\n"
        require(len(payload) <= 4096, "QA request unexpectedly large")
        started = time.monotonic()
        timer = threading.Timer(RPC_TIMEOUT, self._expire)
        timer.daemon = True
        timer.start()
        try:
            self.process.stdin.write(payload)
            self.process.stdin.flush()
            try:
                line = self.output.get(timeout=RPC_TIMEOUT)
            except queue.Empty as error:
                self._expire()
                raise TimeoutError(f"Frozen RPC timed out: {method}") from error
            if self.expired.is_set():
                raise TimeoutError(f"Frozen RPC deadline expired: {method}")
            if isinstance(line, BaseException):
                raise line
            response = json.loads(line.decode("utf-8"))
            require(isinstance(response, dict) and response.get("version") == 1 and response.get("id") == identifier,
                    f"Invalid frozen RPC envelope for {method}")
            require("error" not in response and "result" in response, f"Frozen RPC {method}: {response}")
            self.evidence["rpc"].append({"id": identifier, "method": method, "seconds": time.monotonic() - started,
                                         "responseBytes": len(line), "responseSha256": hashlib.sha256(line).hexdigest()})
            return response["result"]
        finally:
            timer.cancel()

    def __exit__(self, error_type, error, trace):
        try:
            if error_type is not None:
                self._kill()
            else:
                self.process.stdin.close()
            try:
                code = self.process.wait(timeout=SHUTDOWN_TIMEOUT)
            except subprocess.TimeoutExpired:
                self._kill()
                self.process.wait(timeout=SHUTDOWN_TIMEOUT)
                if error_type is None:
                    raise TimeoutError("Frozen worker did not shut down cleanly")
            else:
                self.evidence["exitCode"] = code
                self.evidence["cleanExit"] = code == 0 and not self.evidence["forcedTermination"]
                if error_type is None:
                    require(self.evidence["cleanExit"], f"Frozen worker exit was not clean: {code}")
        finally:
            self.watchdog.cancel()
            self.stopped.set()
            self._kill()
            self.process.wait(timeout=SHUTDOWN_TIMEOUT)
            self.reader.join(timeout=2)
            for stream in (self.process.stdin, self.process.stdout, self.log):
                stream.close()
            require(not self.reader.is_alive(), "QA stdout reader did not stop")


def wait_job(worker, started):
    deadline = time.monotonic() + SCAN_TIMEOUT
    previous = None
    while time.monotonic() < deadline:
        matches = [job for job in worker.request("jobs") if job["id"] == started["jobId"]]
        require(len(matches) == 1, "Started scan job missing")
        job = matches[0]
        if job["state"] in {"failed", "cancelled", "paused"}:
            raise AssertionError(f"Frozen scan did not complete: {job}")
        if job["state"] == "completed":
            require("progress" in job, "Package lacks persisted library progress")
            if job["progress"].get("stage") == "completed" and job == previous:
                return job
        previous = job
        time.sleep(.5)
    raise TimeoutError(f"Scan did not settle within {SCAN_TIMEOUT} seconds")


def check_progress(job, repeated=False):
    require(job["state"] == "completed", "Scan state is not completed")
    progress = job["progress"]
    require(progress["version"] == 1 and progress["jobId"] == job["id"] and progress["runId"], "Invalid progress identity")
    require(progress["stage"] == "completed" and progress["discoveryComplete"] and progress["indexPlanReady"],
            "Progress did not finish discovery/index planning")
    require(progress["discovered"] == FILE_COUNT, "Wrong discovered file count")
    metadata = progress["metadata"]
    expected = {"total": FILE_COUNT, "processed": FILE_COUNT, "extracted": 1, "empty": 1,
                "failed": 1, "unsupported": 0, "description": 1, "keywords": 1}
    require(all(metadata.get(key) == value for key, value in expected.items()), f"Metadata state counts incorrect: {metadata}")
    require(metadata["reused"] in ({2, 3} if repeated else {0}), "Successful metadata receipts were not reused")
    for component in ("vectors", "ucs"):
        counts = progress[component]
        expected = {"total": FILE_COUNT, "processed": FILE_COUNT, "failed": 0,
                    "written": 0 if repeated else FILE_COUNT, "reused": FILE_COUNT if repeated else 0}
        require(all(counts.get(key) == value for key, value in expected.items()), f"Uncommitted or wrong {component} counts: {counts}")
    if not repeated or metadata["reused"] == 2:
        require(any(entry["stage"] == "metadata" for entry in progress["recentErrors"]), "Metadata failure lacks progress evidence")


def catalog_snapshot(qa, fixtures, identity):
    database = owned(qa / "data/app.sqlite3", qa)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
        require(versions == list(range(1, 9)), "Worker catalog no longer schema8")
        files = [dict(row) for row in connection.execute("SELECT * FROM audio_files ORDER BY id")]
        vectors = [dict(row) for row in connection.execute("SELECT * FROM vector_rows ORDER BY file_id")]
        generations = [dict(row) for row in connection.execute("SELECT * FROM vector_generations ORDER BY id")]
        components = [dict(row) for row in connection.execute("SELECT * FROM component_state ORDER BY audio_file_id,component")]
        details = {row["file_id"]: dict(row) for row in connection.execute("SELECT * FROM audio_details")}
        failures = [dict(row) for row in connection.execute("SELECT * FROM scan_failures ORDER BY id")]
        fts = {}
        for name, fixture in fixtures.items():
            for query in fixture["queries"]:
                fts[query] = [row[0] for row in connection.execute(
                    "SELECT rowid FROM detail_fts WHERE detail_fts MATCH ? ORDER BY rowid", ('"' + query + '"',))]
    require(len(files) == len(vectors) == len(details) == FILE_COUNT, "Committed file/vector/detail counts differ")
    require({row["file_name"] for row in files} == set(fixtures), "Catalog includes non-fixture files")
    require(len({row["library_id"] for row in files}) == 1 and all(row["available"] for row in files), "Wrong library availability")
    component_map = {(row["audio_file_id"], row["component"]): row for row in components}
    receipts, classifications = {}, {}
    for row in files:
        name, file_id = row["file_name"], row["id"]
        fixture = fixtures[name]
        require(Path(row["path"]).resolve() == Path(fixture["path"]), "Catalog source escaped synthetic fixtures")
        detail = details[file_id]
        metadata = json.loads(detail["metadata_json"])
        receipt = metadata["embedded_metadata"]
        require(receipt["version"] == METADATA_VERSION and receipt["state"] == fixture["state"], "Wrong embedded receipt version/state")
        require(receipt["fields"] == fixture["fields"] and receipt["provenance"] == fixture["provenance"], "Embedded fields/provenance mismatch")
        require(receipt["source"] == [row["size_bytes"], row["modified_ns"]], "Receipt source identity mismatch")
        if fixture["state"] == "failed":
            require(receipt["error"], "Failed metadata receipt lacks error")
        require(component_map[(file_id, "metadata")]["state"] == fixture["state"], "Metadata component state differs")
        for component in ("clap", "ucs"):
            require(component_map[(file_id, component)]["state"] == "complete", f"Uncommitted {component} receipt")
        require(detail["ucs_catid"] and detail["ucs_category"] and detail["ucs_subcategory"], "UCS category not committed")
        require(isinstance(detail["ucs_confidence"], (float, int)) and math.isfinite(detail["ucs_confidence"]), "Invalid UCS confidence")
        top = metadata["ucs_classifier"][0]
        require(top["catid"] == detail["ucs_catid"] and top["category_en"] == detail["ucs_category"] and
                top["subcategory_en"] == detail["ucs_subcategory"], "Classifier receipt differs from category")
        require((detail["duration_ms"], detail["sample_rate"], detail["channels"]) == (1000, 48000, 1), "Metadata-corrupt fixture is not valid PCM to bundled decoder")
        for field, value in fixture["fields"].items():
            require(detail[field] == value, "Embedded text not projected to catalog")
        for query in fixture["queries"]:
            require(fts[query] == [file_id], f"Embedded keyword absent from detail FTS: {query}")
        receipts[name] = receipt
        classifications[name] = metadata["ucs_classifier"]
    require(failures and all(row["error_code"] == "metadata" and Path(row["path"]).name == "qa_bad_xml.wav" for row in failures),
            "Unexpected vector/UCS/PCM failure, or missing metadata failure")
    artifacts = {}
    require(generations and sum(row["row_count"] for row in generations) == FILE_COUNT, "Wrong committed generation sizes")
    for generation in generations:
        require(generation["state"] == "active" and generation["dimension"] == 512 and generation["embedding_space_id"] == SPACE,
                "Wrong active generation identity")
        matrix = owned(generation["matrix_path"], qa / "data")
        identifiers = owned(generation["ids_path"], qa / "data")
        require(matrix.stat().st_size == generation["row_count"] * 512 * 4, "Committed matrix size incorrect")
        require(0 < generation["row_count"] <= FILE_COUNT, "Unexpected matrix row bound")
        values = struct.unpack("<" + str(generation["row_count"] * 512) + "f", matrix.read_bytes())
        for offset in range(0, len(values), 512):
            vector = values[offset:offset + 512]
            require(all(math.isfinite(value) for value in vector) and .98 <= math.sqrt(sum(value * value for value in vector)) <= 1.02,
                    "Committed CLAP vector is invalid")
        ids = read_json(identifiers, 65536)
        require(len(ids) == generation["row_count"], "Generation ID mapping size incorrect")
        rows = [row for row in vectors if row["generation_id"] == generation["id"]]
        require(len(rows) == generation["row_count"] and all(0 <= row["row_index"] < len(ids) and ids[row["row_index"]] == row["file_id"] for row in rows),
                "Committed vector rows do not match generation IDs")
        manifest_path = owned(matrix.parent / "manifest.json", qa / "data")
        manifest = read_json(manifest_path, 131072)
        require(manifest["modelHashes"] == identity["manifestDeclaredModelHashes"], "Generation is not tied to verified bundled model hashes")
        require(manifest["embeddingSpaceId"] == SPACE and manifest["rowCount"] == len(ids), "Generation manifest differs")
        for artifact in (matrix, identifiers, manifest_path):
            artifacts[str(artifact.relative_to(qa))] = digest(artifact)
    generation_directories = sorted(str(path.relative_to(qa)) for path in (qa / "data/libraries").glob("*/generations/*") if path.is_dir())
    require(len(generation_directories) == len(generations), "Orphan or extra generation directory")
    return {"schema": versions, "files": files, "vectors": vectors, "generations": generations, "components": components,
            "receipts": receipts, "classifications": classifications, "artifacts": artifacts,
            "generationDirectories": generation_directories, "fts": fts, "failures": failures}


def check_reuse(first, second):
    for key in ("files", "generations", "vectors", "artifacts", "classifications"):
        require(first[key] == second[key], f"Rescan changed {key} instead of reusing")
    if "generationDirectories" in first:
        require(first["generationDirectories"] == second["generationDirectories"], "Generation directories grew")
    for name, receipt in first["receipts"].items():
        if receipt["state"] != "failed":
            require(second["receipts"].get(name) == receipt, f"Successful embedded receipt changed: {name}")


def check_queries_and_facets(worker, fixtures, snapshot):
    records = {row["file_name"]: row for row in snapshot["files"]}
    evidence = {"queries": [], "details": {}}
    for name, fixture in fixtures.items():
        file_id = records[name]["id"]
        detail = worker.request("detail", {"file_id": file_id})
        require(detail["metadata"]["embedded_metadata"] == snapshot["receipts"][name], "RPC detail provenance differs from receipt")
        top = snapshot["classifications"][name][0]
        require((detail["ucsCatid"], detail["ucsCategory"], detail["ucsSubcategory"]) ==
                (top["catid"], top["category_en"], top["subcategory_en"]), "RPC detail category differs")
        for field in ("description", "vendor", "collection"):
            require(detail[field] == fixture["fields"].get(field, ""), "RPC detail text differs")
        evidence["details"][name] = detail
        for query in fixture["queries"]:
            result = worker.request("search", {"query": query, "mode": "keyword", "limit": 20})
            require(result["total"] == 1 and [row["id"] for row in result["results"]] == [file_id], f"Packaged keyword FTS miss: {query}")
            require(not result.get("warning"), f"Keyword query degraded: {result.get('warning')}")
            evidence["queries"].append({"query": query, "fileId": file_id, "result": result})
    facets = worker.request("facets")["categories"]
    expected = Counter(classification[0]["catid"] for classification in snapshot["classifications"].values())
    require({entry["catid"]: entry["count"] for entry in facets} == dict(expected), "Facets do not reflect newly committed UCS counts")
    for entry in facets:
        top = next(value[0] for value in snapshot["classifications"].values() if value[0]["catid"] == entry["catid"])
        require((entry["category"], entry["subcategory"]) == (top["category_en"], top["subcategory_en"]), "Facet category label differs")
    evidence["facets"] = facets
    return evidence


def check_health(worker, qa, portable, expected):
    health = worker.request("health")
    require(Path(health["dataRoot"]).resolve() == qa / "data" and
            Path(health["modelRoot"]).resolve() == portable / "resources/models", "Worker escaped isolated data/bundled models")
    require(health["files"] == health["vectors"] == expected, "Health committed counts incorrect")
    require(health["embeddingSpaceId"] == SPACE and health["dimension"] == 512, "Worker model identity incorrect")
    return health


def run(portable):
    qa = make_qa()
    print(json.dumps({"qa": str(qa), "report": str(qa / "report.json")}), flush=True)
    report = {"version": 1, "status": "running", "portable": str(portable), "qa": str(qa),
              "actualPersonalProfileUsedByWorker": False, "desktopUiLaunched": False,
              "syntheticFixturesOnly": True, "sessions": [], "stage": "bootstrap"}
    fixtures = None
    try:
        report["packageBefore"] = package_identity(portable)
        report["schemaSqlSha256"] = seed_schema(qa)
        fixtures = write_fixtures(qa)
        report["fixtures"] = fixtures
        report["sourceBefore"] = source_hashes(qa, fixtures)
        with FrozenWorker(portable, qa, "first") as worker:
            report["sessions"].append(worker.evidence)
            report["initialHealth"] = check_health(worker, qa, portable, 0)
            require(worker.request("jobs") == [], "Fresh QA unexpectedly contains jobs")
            require(worker.request("facets")["categories"] == [], "Fresh facets are not empty")
            report["stage"] = "first_scan"
            first = wait_job(worker, worker.request("start_scan", {"root": str(qa / "audio")}))
            report["firstJob"] = first
            check_progress(first)
            first_snapshot = catalog_snapshot(qa, fixtures, report["packageBefore"])
            report["firstCatalog"] = first_snapshot
            report["firstHealth"] = check_health(worker, qa, portable, FILE_COUNT)
            report["firstQueriesAndFacets"] = check_queries_and_facets(worker, fixtures, first_snapshot)
            require(source_hashes(qa, fixtures) == report["sourceBefore"], "First scan altered source files")
            report["stage"] = "repeat_scan"
            second = wait_job(worker, worker.request("start_scan", {"root": str(qa / "audio")}))
            report["secondJob"] = second
            require(second["id"] != first["id"] and second["progress"]["runId"] != first["progress"]["runId"], "Rescan reused run identity")
            check_progress(second, repeated=True)
            second_snapshot = catalog_snapshot(qa, fixtures, report["packageBefore"])
            report["secondCatalog"] = second_snapshot
            check_reuse(first_snapshot, second_snapshot)
            require(worker.request("facets")["categories"] == report["firstQueriesAndFacets"]["facets"], "Rescan changed category facets")
            before_restart = {job["id"]: job["progress"] for job in worker.request("jobs")}
            require(set(before_restart) == {first["id"], second["id"]}, "Unexpected jobs before restart")
            report["progressBeforeRestart"] = before_restart
            require(source_hashes(qa, fixtures) == report["sourceBefore"], "Repeat scan altered source files")
        report["stage"] = "restart"
        with FrozenWorker(portable, qa, "restart") as worker:
            report["sessions"].append(worker.evidence)
            report["restartHealth"] = check_health(worker, qa, portable, FILE_COUNT)
            jobs = worker.request("jobs")
            require(all(job["state"] == "completed" for job in jobs), "Completed job did not persist across restart")
            after_restart = {job["id"]: job["progress"] for job in jobs}
            report["progressAfterRestart"] = after_restart
            require(after_restart == before_restart, "Progress receipts changed across clean worker restart")
            restarted = catalog_snapshot(qa, fixtures, report["packageBefore"])
            check_reuse(second_snapshot, restarted)
            report["restartCatalog"] = restarted
            report["restartQueriesAndFacets"] = check_queries_and_facets(worker, fixtures, restarted)
            require(report["restartQueriesAndFacets"]["facets"] == report["firstQueriesAndFacets"]["facets"], "Restart changed category facets")
        report["packageAfter"] = package_identity(portable)
        require(report["packageBefore"] == report["packageAfter"], "Candidate package identity changed during QA")
        report["stage"] = "complete"
        report["status"] = "passed"
    except BaseException as error:
        report["status"] = "failed"
        report["error"] = {"type": type(error).__name__, "message": str(error)[:8192], "traceback": traceback.format_exc()[-16384:]}
        raise
    finally:
        try:
            if fixtures is not None:
                report["sourceAfter"] = source_hashes(qa, fixtures)
                report["sourceUnchanged"] = report["sourceAfter"] == report.get("sourceBefore")
                if not report["sourceUnchanged"]:
                    report["status"] = "failed"
        except Exception as error:
            report["status"] = "failed"
            report["sourceHashError"] = str(error)
        report["finishedAt"] = datetime.now(timezone.utc).isoformat()
        with (qa / "report.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
    require(report["status"] == "passed", "Verification failed; inspect isolated report.json")
    print(json.dumps({"status": report["status"], "report": str(qa / "report.json"),
                      "files": FILE_COUNT, "cleanRestarts": True, "sourceUnchanged": report["sourceUnchanged"]}), flush=True)
    return report


def parse_args(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--portable", required=True, type=Path, help="NEW package directory inside this checkout's portable-candidates")
    return parser.parse_args(arguments)


def main():
    arguments = parse_args()
    run(validate_portable(arguments.portable))


if __name__ == "__main__":
    main()

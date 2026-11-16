import argparse
import hashlib
import json
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from contextlib import closing
from pathlib import Path


MAX_RESPONSE_BYTES = 8 * 1024 * 1024
RPC_TIMEOUT = 10.0
STARTUP_TIMEOUT = 60.0
HELD_SEARCH_TIMEOUT = 2.0


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class JsonlWorker:
    def __init__(self, command, directory, environment, label):
        self.label = label
        self.buffer = bytearray()
        self.reader = None
        self.requests = {}
        self.consumed = set()
        self.methods = {}
        self.record = {"label": label, "pid": None, "outcome": "starting", "exitCode": None}
        self.log = (directory / f"{label}.stderr.log").open("wb")
        try:
            self.process = subprocess.Popen(
                command, cwd=directory, env=environment, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=self.log, bufsize=0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except BaseException:
            self.log.close()
            raise
        self.record.update(pid=self.process.pid, outcome="running")

    def send(self, method, params=None):
        require(self.process.poll() is None, f"{self.label}: worker exited before {method}")
        request_id = str(uuid.uuid4())
        encoded = (json.dumps({"version": 1, "id": request_id, "method": method,
                               "params": params or {}}, allow_nan=False) + "\n").encode("utf-8")
        require(len(encoded) <= 4096, "Verifier requests must fit a small pipe write")
        written = self.process.stdin.write(encoded)
        require(written == len(encoded), f"{self.label}: incomplete request write")
        self.requests[request_id] = method
        self.methods[method] = self.methods.get(method, 0) + 1
        return request_id

    def _read_frame(self, received):
        try:
            while True:
                boundary = self.buffer.find(b"\n")
                if boundary >= 0:
                    require(boundary + 1 <= MAX_RESPONSE_BYTES, "Worker response exceeds the frame limit")
                    frame = bytes(self.buffer[:boundary + 1])
                    del self.buffer[:boundary + 1]
                    received.put_nowait(frame)
                    return
                require(len(self.buffer) < MAX_RESPONSE_BYTES, "Worker response is oversized or unterminated")
                chunk = os.read(self.process.stdout.fileno(), min(65536, MAX_RESPONSE_BYTES - len(self.buffer)))
                require(chunk, f"{self.label}: worker stdout closed without a complete response")
                self.buffer.extend(chunk)
        except BaseException as error:
            received.put_nowait(error)

    def receive(self, request_id, timeout=RPC_TIMEOUT):
        require(request_id in self.requests and request_id not in self.consumed, "Unknown or consumed request ID")
        require(self.reader is None or not self.reader.is_alive(), "Previous response reader is still active")
        received = queue.Queue(maxsize=1)
        self.reader = threading.Thread(target=self._read_frame, args=(received,),
                                       name=f"history-verifier-{self.process.pid}", daemon=True)
        self.reader.start()
        try:
            frame = received.get(timeout=timeout)
        except queue.Empty as error:
            raise TimeoutError(f"{self.label}: {self.requests[request_id]} response exceeded {timeout:.2f}s") from error
        self.reader.join(timeout=1)
        require(not self.reader.is_alive(), "Response reader did not stop after delivering a frame")
        if isinstance(frame, BaseException):
            raise frame
        response = json.loads(frame.decode("utf-8"))
        require(isinstance(response, dict) and response.get("version") == 1 and response.get("id") == request_id,
                f"{self.label}: invalid or mismatched response envelope")
        self.consumed.add(request_id)
        require("error" not in response, f"{self.label}: RPC {self.requests[request_id]} failed: {str(response.get('error'))[:500]}")
        require("result" in response, f"{self.label}: response has no result")
        return response["result"]

    def request(self, method, params=None, timeout=RPC_TIMEOUT):
        return self.receive(self.send(method, params), timeout)

    def kill(self):
        require(self.process.poll() is None, f"{self.label}: worker exited before the controlled crash")
        self.process.kill()
        self.record.update(outcome="forced_kill", exitCode=self.process.wait(timeout=10))

    def eof(self):
        self.process.stdin.close()
        code = self.process.wait(timeout=15)
        self.record.update(outcome="normal_eof", exitCode=code)
        require(code == 0, f"{self.label}: EOF exit code was {code}")

    def cleanup(self):
        try:
            if self.process.poll() is None:
                self.process.kill()
                self.record.update(outcome="failure_cleanup_kill", exitCode=self.process.wait(timeout=10))
        finally:
            self.record["exitCode"] = self.process.poll()
            if self.reader is not None:
                self.reader.join(timeout=2)
            self.record["readerStopped"] = self.reader is None or not self.reader.is_alive()
            self.record["exited"] = self.process.poll() is not None
            self.record["requests"] = dict(self.methods)
            for stream in (self.process.stdin, self.process.stdout, self.log):
                try:
                    stream.close()
                except OSError:
                    pass


def journal_events(data):
    journal = data / "search-history.sqlite3"
    if not journal.exists():
        return []
    with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY used_at,receipt_id")]


def journal_event(data, query, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            events = [event for event in journal_events(data) if json.loads(event["options_json"])["query"] == query]
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            events = []
        if events:
            require(len(events) == 1, "Root query was durably accepted more than once")
            return events[0]
        time.sleep(0.01)
    raise TimeoutError("No durable journal acceptance was observed before the deadline")


def primary_snapshot(data, expected=None):
    with closing(sqlite3.connect((data / "app.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=0.1)) as connection:
        connection.execute("BEGIN")
        raw = connection.execute("SELECT query,mode,used_at FROM search_history").fetchall()
        options = connection.execute("SELECT signature,options_json,used_at FROM user_search_history").fetchall()
    if expected is None:
        require(not raw and not options, "Primary projection was partial or occurred before the controlled release")
    else:
        normalized = json.loads(expected["options_json"])
        require(raw == [(normalized["query"], normalized["mode"], expected["used_at"])], "Raw history is missing, duplicated, or reordered")
        require(options == [(expected["signature"], expected["options_json"], expected["used_at"])], "Options history does not match the same atomic snapshot")
    return {"rawRows": len(raw), "optionsRows": len(options), "singleReadTransaction": True}


def await_receipt(worker, accepted, state):
    deadline = time.monotonic() + RPC_TIMEOUT
    while time.monotonic() < deadline:
        status = worker.request("search_history_status", {"receipt_ids": [accepted["receiptId"]]},
                                timeout=max(0.01, deadline - time.monotonic()))
        require(status.get("version") == 1 and len(status.get("receipts", [])) == 1, "Invalid history status response")
        receipt = status["receipts"][0]
        require(receipt["receiptId"] == accepted["receiptId"] and receipt["usedAt"] == accepted["usedAt"]
                and receipt["durable"] is True, "Receipt identity, frozen timestamp, or durability changed")
        if receipt["state"] == state:
            return receipt
        require(receipt["state"] == "pending", f"Expected {state}, observed {receipt['state']}: {receipt.get('error')}")
        time.sleep(0.02)
    raise TimeoutError(f"History receipt never reached {state}")


def receipt_from_event(event):
    return {"receiptId": event["receipt_id"], "usedAt": event["used_at"],
            "state": event["state"], "durable": True, "error": event["error"]}


class Verification:
    def __init__(self, project, portable, python_worker):
        self.project = project
        self.directory = project / ".cache" / f"history-verifier-{uuid.uuid4()}"
        self.directory.mkdir(parents=True)
        self.models = self.directory / "empty-models"
        self.models.mkdir()
        self.owned = []
        executable = project / ".venv/Scripts/python.exe" if python_worker else portable / "resources/worker/sfx-worker.exe"
        require(executable.is_file() and executable.resolve().drive.upper() == "E:", "Worker executable must exist on E:")
        self.command = [str(executable), "-B", "-u", "-m", "sfx_model_kit.desktop_worker"] if python_worker else [str(executable)]
        self.environment = dict(os.environ, PYTHONPATH=str(project / "src") if python_worker else "", PYTHONHOME="",
                                PYTHONDONTWRITEBYTECODE="1", SFX_MODEL_ROOT=str(self.models),
                                SFX_FFMPEG=str(self.models / "unused-ffmpeg.exe"), TEMP=str(self.directory), TMP=str(self.directory),
                                OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
        self.report = {"version": 1, "passed": False, "qaRoot": str(self.directory),
                       "mode": "python-worker" if python_worker else "packaged-worker", "workerPath": str(executable),
                       "workerSha256": self.digest(executable), "scenarios": {}, "processes": [],
                       "flags": {"hiddenWorkersOnly": True, "noUserAudio": True, "noModelsRequired": True,
                                 "noDesktopControl": True, "boundedResponseWaits": True}}

    @staticmethod
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def fixture(self, name):
        data = self.directory / name / "data"
        data.mkdir(parents=True)
        require(data.resolve().is_relative_to(self.directory.resolve()), "Fixture escaped its owned directory")
        with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript((self.project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text(encoding="utf-8"))
        return data

    def start(self, data, label):
        worker = JsonlWorker(self.command + ["--data", str(data), "--models", str(self.models)],
                             self.directory, self.environment, label)
        self.owned.append(worker)
        health = worker.request("health", timeout=STARTUP_TIMEOUT)
        require(Path(health["dataRoot"]).resolve() == data.resolve() and Path(health["modelRoot"]).resolve() == self.models,
                "Worker is not using the owned fixture and empty model directory")
        require(health["files"] == 0 and health["vectors"] == 0, "Fixture unexpectedly contains assets or vectors")
        require(health.get("searchHistory", {}).get("version") == 1, "Worker does not expose durable search history")
        return worker

    def crash_scenario(self, lost_response, retrieval_policy=None):
        name = "lost-response" if lost_response else "accepted-crash"
        if retrieval_policy is not None:
            name += "-" + retrieval_policy["mode"]
        query = f"history verifier {name}"
        data = self.fixture(name)
        original = self.start(data, name + "-original")
        with closing(sqlite3.connect(data / "app.sqlite3", timeout=0.1)) as writer:
            try:
                writer.execute("BEGIN IMMEDIATE")
                started = time.monotonic()
                params = {"query": query, "mode": "keyword"}
                if retrieval_policy is not None:
                    params["retrieval_policy"] = retrieval_policy
                request_id = original.send("search", params)
                if lost_response:
                    event = journal_event(data, query)
                    accepted = receipt_from_event(event)
                    require(request_id not in original.consumed and original.buffer == b"", "Lost response was consumed")
                else:
                    result = original.receive(request_id, timeout=HELD_SEARCH_TIMEOUT)
                    require(result["total"] == 0 and result["results"] == [], "Keyword fixture search unexpectedly returned assets")
                    accepted = result["historyReceipt"]
                    event = journal_event(data, query)
                    require(accepted["receiptId"] == event["receipt_id"] and accepted["usedAt"] == event["used_at"], "Response is not backed by the durable journal")
                elapsed = round((time.monotonic() - started) * 1000, 2)
                require(json.loads(event["options_json"]).get("retrievalPolicy") == retrieval_policy, "Durable acceptance changed the optional retrieval policy")
                require(writer.in_transaction and accepted["durable"] is True and accepted["state"] == "pending", "Acceptance was not durably pending under the held writer")
                primary_snapshot(data)
                original.kill()
                event = journal_event(data, query)
                require(event["state"] == "pending", "Crash was not observed before projection")
                primary_snapshot(data)
            finally:
                writer.rollback()
        recovered = self.start(data, name + "-recovered")
        status = recovered.request("search_history_status")
        organization = recovered.request("organization")
        discovered = next((entry for entry in organization["searchHistory"] if entry["options"]["query"] == query), None)
        require(discovered is not None and discovered["usedAt"] == accepted["usedAt"], "Restart did not discover the accepted search without rerunning it")
        require(discovered["options"] == json.loads(event["options_json"]), "Restart changed the accepted query options or policy")
        committed = await_receipt(recovered, accepted, "committed")
        snapshot = primary_snapshot(data, event)
        require(len(journal_events(data)) == 1 and recovered.methods.get("search", 0) == 0, "Recovery reran or duplicated the root search")
        recovered.eof()
        return {"passed": True, "receiptId": committed["receiptId"], "usedAt": committed["usedAt"],
                "acceptanceObservedMs": elapsed, "writerHeldUntilAfterKill": True, "pendingAtKill": True,
                "responseConsumed": not lost_response, "defaultStatusDiscoveredReceipt": any(entry["receiptId"] == accepted["receiptId"] for entry in status["receipts"]),
                "organizationDiscoveredHistory": True, "recoveredWithoutSearch": True, "atomicProjection": snapshot,
                "retrievalPolicy": retrieval_policy, "optionsRecoveredExactly": True}

    def failed_retry_scenario(self):
        data = self.fixture("failed-retry")
        original = self.start(data, "failed-original")
        with closing(sqlite3.connect(data / "app.sqlite3", timeout=0.1)) as connection:
            connection.execute("CREATE TRIGGER verifier_refuse_history BEFORE INSERT ON user_search_history BEGIN SELECT RAISE(ABORT, 'history verifier permanent rejection'); END")
        result = original.request("search", {"query": "history verifier failure", "mode": "keyword"})
        require(result["total"] == 0 and result["results"] == [], "Failure fixture returned unexpected assets")
        accepted = result["historyReceipt"]
        failed = await_receipt(original, accepted, "failed")
        require("history verifier permanent rejection" in failed["error"], "Expected the owned permanent write error")
        primary_snapshot(data)
        before = {entry["receipt_id"] for entry in journal_events(data)}
        browse = original.request("search", {"query": "", "mode": "keyword"})
        page = original.request("search", {"session_id": browse["sessionId"], "limit": 1})
        original.request("search", {"session_id": result["sessionId"], "limit": 1})
        require("historyReceipt" not in browse and "historyReceipt" not in page, "Empty browse acquired a receipt")
        require(before == {entry["receipt_id"] for entry in journal_events(data)} == {accepted["receiptId"]}, "Browse or paging enqueued another event")
        original.eof()
        recovered = self.start(data, "failed-recovered")
        status = recovered.request("search_history_status")
        require(any(entry["receiptId"] == accepted["receiptId"] and entry["state"] == "failed" and entry["durable"] is True
                    for entry in status["receipts"]), "Default status did not discover the durable failed receipt after restart")
        organization = recovered.request("organization")
        require(any(entry.get("receiptId") == accepted["receiptId"] and entry.get("historyState") == "failed"
                    for entry in organization["searchHistory"]), "Failed history is not visible after restart")
        with closing(sqlite3.connect(data / "app.sqlite3", timeout=0.1)) as connection:
            connection.execute("DROP TRIGGER verifier_refuse_history")
        recovered.request("retry_search_history", {"receipt_ids": [accepted["receiptId"]]})
        committed = await_receipt(recovered, accepted, "committed")
        snapshot = primary_snapshot(data, journal_event(data, "history verifier failure"))
        recovered.eof()
        return {"passed": True, "receiptId": committed["receiptId"], "usedAt": committed["usedAt"],
                "failedSurvivedRestart": True, "defaultStatusDiscoveredFailed": True, "explicitRetryCommitted": True,
                "emptyBrowseNoEvent": True, "pagingNoEvent": True, "failureRolledBackBothTables": True,
                "atomicProjection": snapshot, "normalEOFExitZero": True}

    def run(self):
        try:
            self.report["scenarios"]["acceptedCrash"] = self.crash_scenario(False)
            self.report["scenarios"]["lostResponse"] = self.crash_scenario(True)
            self.report["scenarios"]["failedRetry"] = self.failed_retry_scenario()
            self.report["scenarios"]["autoPolicyCrash"] = self.crash_scenario(False, {"version": 1, "mode": "auto"})
            self.report["scenarios"]["manualPolicyLostResponse"] = self.crash_scenario(True, {"version": 1, "mode": "manual", "threshold": .25})
            self.report["passed"] = True
        except BaseException as error:
            self.report["error"] = {"type": type(error).__name__, "message": str(error)[:1000]}
            (self.directory / "verifier.log").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            for worker in self.owned:
                try:
                    worker.cleanup()
                except BaseException as error:
                    self.report.setdefault("cleanupErrors", []).append(f"{worker.label}: {error}"[:500])
                self.report["processes"].append(worker.record)
            clean = all(worker.record.get("exited") and worker.record.get("readerStopped") for worker in self.owned)
            self.report["flags"]["allOwnedProcessesExited"] = clean
            self.report["passed"] &= clean and not self.report.get("cleanupErrors")
            path = self.directory / "report.json"
            self.report["reportPath"] = str(path)
            path.write_text(json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(self.report, ensure_ascii=False, separators=(",", ":")), flush=True)
        return 0 if self.report["passed"] else 1


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Verify durable history through hidden isolated worker JSONL RPCs; fixtures and logs remain in E-drive .cache")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--portable", type=Path, help="Portable directory inside this project's portable or portable-candidates folder")
    choice.add_argument("--python-worker", action="store_true", help="Run the project .venv Python worker instead of a package")
    arguments = parser.parse_args()
    if os.name != "nt" or project.drive.upper() != "E:":
        parser.error("This verifier requires the Windows E-drive project workspace")
    portable = arguments.portable.resolve() if arguments.portable else None
    if portable is not None and not any(portable.is_relative_to(project / folder) for folder in ("portable", "portable-candidates")):
        parser.error("Portable directory must stay inside this project's portable or portable-candidates folder")
    return Verification(project, portable, arguments.python_worker).run()


if __name__ == "__main__":
    raise SystemExit(main())

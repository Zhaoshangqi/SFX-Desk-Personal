import copy
import hashlib
import json
import logging
import os
from pathlib import Path
import time
import uuid

from .desktop_store import now


MAX_RECEIPT_BYTES = 128 * 1024


def receipt_path(root, job_id):
    key = hashlib.sha256(str(job_id).encode("utf8")).hexdigest()
    return Path(root) / "index-progress" / (key + ".json")


def read_progress(root, job_id):
    path = receipt_path(root, job_id)
    try:
        with path.open("rb") as stream:
            payload = stream.read(MAX_RECEIPT_BYTES + 1)
        if len(payload) > MAX_RECEIPT_BYTES:
            return None
        receipt = json.loads(payload)
        if not isinstance(receipt, dict) or receipt.get("jobId") != job_id or receipt.get("version") != 1:
            return None
        for key in ("runId", "stage", "updatedAt"):
            if not isinstance(receipt.get(key), str) or not receipt[key]:
                return None
        if type(receipt.get("discoveryComplete")) is not bool or type(receipt.get("discovered")) is not int or receipt["discovered"] < 0:
            return None
        for stage, fields in (("metadata", ("processed", "extracted", "empty", "unsupported", "failed", "reused", "description", "keywords")),
                              ("vectors", ("processed", "written", "reused", "failed")), ("ucs", ("processed", "written", "reused", "failed"))):
            counts = receipt.get(stage)
            if not isinstance(counts, dict) or any(type(counts.get(field)) is not int or counts[field] < 0 for field in fields):
                return None
            total = counts.get("total")
            if total is None and stage == "metadata":
                continue
            if type(total) is not int or total < counts["processed"]:
                return None
        if not isinstance(receipt.get("recentErrors"), list):
            return None
        return receipt
    except (OSError, ValueError, TypeError, RecursionError):
        return None


class IndexProgress:
    def __init__(self, root, job_id):
        self.path = receipt_path(root, job_id)
        self.last_saved = 0
        self.retry_after = 0
        self._warning = ""
        self._snapshot = {}
        counts = {"total": 0, "processed": 0, "written": 0, "reused": 0, "failed": 0}
        self.value = {"version": 1, "jobId": job_id, "runId": str(uuid.uuid4()),
                      "stage": "discover", "discovered": 0, "discoveryComplete": False, "indexPlanReady": False,
                      "currentPath": "", "catalogRevision": 0,
                      "metadata": {"total": None, "processed": 0, "extracted": 0, "empty": 0,
                                   "unsupported": 0, "failed": 0, "reused": 0, "description": 0, "keywords": 0},
                      "vectors": dict(counts), "ucs": dict(counts), "recentErrors": [], "updatedAt": now()}
        self.save(force=True)

    def snapshot(self):
        return copy.deepcopy(self._snapshot)

    def _publish_snapshot(self):
        snapshot = copy.deepcopy(self.value)
        if self._warning:
            snapshot["persistenceWarning"] = self._warning
        self._snapshot = snapshot

    def save(self, force=False):
        self.value["updatedAt"] = now()
        self._publish_snapshot()
        if time.monotonic() < self.retry_after or (not force and time.monotonic() - self.last_saved < .3):
            return
        payload = json.dumps(self.value, ensure_ascii=False, allow_nan=False).encode("utf8")
        if len(payload) > MAX_RECEIPT_BYTES:
            raise ValueError("Index progress exceeds its size limit")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".partial")
        created = False
        try:
            with temporary.open("xb") as stream:
                created = True
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            for delay in (0, .02, .05, .1):
                if delay:
                    time.sleep(delay)
                try:
                    temporary.replace(self.path)
                    break
                except PermissionError as error:
                    if delay != .1:
                        continue
                    if not self._warning:
                        logging.getLogger(__name__).warning("Progress snapshot publish deferred: %s", error)
                    self._warning = "进度快照暂时无法保存，扫描继续；稍后自动重试保存。"
                    self.retry_after = time.monotonic() + 2
                    self._publish_snapshot()
                    return
            self.last_saved = time.monotonic()
            self.retry_after = 0
            self._warning = ""
            self._publish_snapshot()
        finally:
            if created:
                try:
                    temporary.unlink(missing_ok=True)
                except PermissionError as error:
                    logging.getLogger(__name__).warning("Cannot remove temporary progress snapshot: %s", error)

    def stage(self, stage, path=None, force=False):
        self.value["stage"] = stage
        if path is not None:
            self.value["currentPath"] = str(path)[:2048]
        self.save(force=force)

    def error(self, stage, path, error):
        self.value["recentErrors"].append({"stage": stage, "path": str(path)[:2048], "message": str(error)[:512]})
        self.value["recentErrors"] = self.value["recentErrors"][-8:]

    def committed(self, force=False):
        self.value["catalogRevision"] += 1
        self.save(force=force)

from __future__ import annotations

import hashlib
import base64
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_reference_preparation import cache_root, harness, wait_done
from test_desktop_service import service
from test_desktop_store import fixture_store
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.request_scheduler import METHOD_LANES, validate_scheduling
from test_worker_scheduling import BlockingService, RunningServer


def test_uploaded_display_name_and_private_source_lookup(harness):
    result = wait_done(harness.service, harness.service.start(
        str(harness.source), display_name="金属碰撞.WAV"))
    assert result["state"] == "completed", result
    assert result["fileName"] == result["reference"]["fileName"] == "金属碰撞.WAV"
    assert "path" not in result and "path" not in result["reference"]
    source, source_hash, duration = harness.service.source_for_preview(result["id"])
    assert source == harness.source
    assert source_hash == hashlib.sha256(harness.source.read_bytes()).hexdigest()
    assert duration == result["reference"]["durationSeconds"]


@pytest.mark.parametrize("display_name", ["../bad.wav", "C:\\bad.wav", "bad.mp3", "", 3, "bad\n.wav", "a" * 256 + ".wav"])
def test_invalid_display_name_never_starts_model(harness, display_name):
    with pytest.raises(ValueError):
        harness.service.start(str(harness.source), display_name=display_name)
    assert harness.runtime_calls == []


def test_private_source_requires_completed_retained_job(harness):
    harness.session.release.clear()
    started = harness.service.start(str(harness.source))
    assert harness.session.entered.wait(3)
    with pytest.raises(ValueError):
        harness.service.source_for_preview(started["id"])
    harness.service.cancel(started["id"])
    harness.session.release.set()
    assert wait_done(harness.service, started)["state"] == "cancelled"
    with pytest.raises(ValueError):
        harness.service.source_for_preview(started["id"])
    with pytest.raises(KeyError):
        harness.service.source_for_preview("missing")


def test_private_source_evicted_with_job(harness):
    first = wait_done(harness.service, harness.service.start(str(harness.source)))
    for _ in range(16):
        wait_done(harness.service, harness.service.start(str(harness.source)))
    with pytest.raises(KeyError):
        harness.service.source_for_preview(first["id"])
    assert len(harness.service._sources) == 16


def test_thread_start_failure_does_not_retain_source(harness, monkeypatch):
    def fail_start(worker):
        raise RuntimeError("thread admission failed")
    monkeypatch.setattr(threading.Thread, "start", fail_start)
    with pytest.raises(RuntimeError, match="admission"):
        harness.service.start(str(harness.source))
    assert harness.service._sources == {}


def test_reference_preview_scope_and_bulk_lane_are_separate():
    token = {"scope": "reference_preview", "generation": 1}
    assert validate_scheduling(token, "preview_external_reference") == token
    assert METHOD_LANES["preview_external_reference"] == "media"
    for method in ("begin", "append", "seal", "start", "release"):
        assert METHOD_LANES[f"{method}_reference_upload"] == "maintenance"
    for method in ("preview", "search", "prepare_clip", "start_external_reference"):
        with pytest.raises(ValueError):
            validate_scheduling(token, method)
    for scope in ("search", "batch", "preview"):
        with pytest.raises(ValueError):
            validate_scheduling({"scope": scope, "generation": 1}, "preview_external_reference")


def test_service_reference_initialization_is_singleton(service, monkeypatch):
    from sfx_model_kit import reference_preparation
    created = []
    class FakePreparation:
        def __init__(self, *args):
            created.append(self)
            time.sleep(0.02)
        def start(self, path):
            return {"id": path}
        def close(self):
            pass
    monkeypatch.setattr(reference_preparation, "ReferencePreparation", FakePreparation)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(service.start_external_reference, [str(index) for index in range(16)]))
    assert len(results) == 16
    assert len(created) == 1


def test_upload_dispatch_retains_name_hash_and_reuses_preparation(service, harness):
    service.reference_preparation = harness.service
    content = harness.source.read_bytes()
    started = service.dispatch("begin_reference_upload", {"file_name": "拖入参考.wav", "size": len(content)})
    token = started["token"]
    acknowledgement = service.dispatch("append_reference_upload", {
        "token": token, "offset": 0, "data": base64.b64encode(content).decode("ascii")})
    assert acknowledgement["offset"] == len(content)
    sealed = service.dispatch("seal_reference_upload", {"token": token})
    job = service.dispatch("start_reference_upload", {"token": token})
    completed = wait_done(harness.service, job)
    assert completed["state"] == "completed", completed
    assert completed["reference"]["sha256"] == sealed["sha256"]
    assert completed["reference"]["fileName"] == "拖入参考.wav"
    assert service.dispatch("start_reference_upload", {"token": token}) == completed
    assert len(harness.session.windows) == 1
    assert service.dispatch("release_reference_upload", {"token": token})["released"]
    assert harness.source.read_bytes() == content


def test_preview_dispatch_uses_private_completed_identity_without_embedding(service, harness, monkeypatch):
    from sfx_model_kit import reference_preview
    service.reference_preparation = harness.service
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    calls = []
    class FakePreview:
        def __init__(self, data_root):
            assert data_root == service.data_root
        def prepare(self, source, source_hash, duration):
            calls.append((source, source_hash, duration))
            return {"path": "owned-preview.wav", "sourceSha256": source_hash}
    monkeypatch.setattr(reference_preview, "ReferencePreviewCache", FakePreview)
    preview = service.dispatch("preview_external_reference", {"job_id": result["id"]})
    assert preview["jobId"] == result["id"]
    assert preview["sourceSha256"] == result["reference"]["sha256"]
    assert calls == [harness.service.source_for_preview(result["id"])]
    assert len(harness.session.windows) == 1
    assert harness.service.status(result["id"]) == result


def test_preview_failure_leaves_reference_usable(service, harness):
    service.reference_preparation = harness.service
    completed = wait_done(harness.service, harness.service.start(str(harness.source)))
    class FailedPreview:
        def prepare(self, *args):
            raise ValueError("source changed after preparation")
    service.reference_previews = FailedPreview()
    with pytest.raises(ValueError, match="source changed"):
        service.preview_external_reference(completed["id"])
    assert harness.service.status(completed["id"]) == completed
    assert len(harness.session.windows) == 1


@pytest.mark.parametrize("method", ["append_reference_upload", "preview_external_reference"])
def test_upload_and_audition_never_occupy_search_lane(method):
    blocked = BlockingService(method)
    server = RunningServer(blocked)
    try:
        server.input.send("slow", method)
        assert blocked.entered.wait(2)
        server.input.send("query", "search")
        assert server.output.receive(timeout=0.75)["id"] == "query"
        blocked.release.set()
        assert server.output.receive()["id"] == "slow"
    finally:
        blocked.release.set()
        server.close()

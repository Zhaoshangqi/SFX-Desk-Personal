from __future__ import annotations

import base64
import copy
import json
import queue
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit import reference_preparation, reference_preview, reference_upload
from sfx_model_kit.request_context import checkpoint
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_reference_preparation import AUDIO_MODEL, MODEL_HASH, cache_root, harness, wait_done
from test_worker_scheduling import RunningServer


@pytest.fixture
def reference_service(service, harness):
    service.reference_preparation = harness.service
    service.model_hashes = {AUDIO_MODEL: MODEL_HASH}
    harness.session.output = np.eye(1, 512, dtype=np.float32)

    def forbidden_encoding(*args, **kwargs):
        pytest.fail("Prepared-vector search must not encode text or reopen source audio")

    service.runtime.embed_text = forbidden_encoding
    service.runtime.embed_audio = forbidden_encoding
    return service


@pytest.fixture
def prepared(reference_service, harness):
    result = wait_done(harness.service, reference_service.start_external_reference(str(harness.source)))
    assert result["state"] == "completed", result
    return result


@pytest.fixture
def audition(harness, monkeypatch):
    decoder = harness.root / "review-decoder.exe"
    decoder.write_bytes(b"deterministic decoder identity; never executed")
    state = SimpleNamespace(entered=threading.Event(), release=threading.Event(), calls=[], failure=None)
    state.release.set()

    def decode(arguments):
        state.calls.append(arguments)
        state.entered.set()
        assert state.release.wait(5), "review decoder was not released"
        checkpoint()
        if state.failure is not None:
            raise state.failure
        with wave.open(str(arguments[-1]), "wb") as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(48000)
            output.writeframes(b"\x00\x10\x00\xf0" * len(harness.pcm))

    monkeypatch.setattr(reference_preview, "resolve_ffmpeg", lambda: decoder)
    monkeypatch.setattr(reference_preview, "run_ffmpeg", decode)
    try:
        yield state
    finally:
        state.release.set()


def send(server, request_id, method, params=None, scope=None, generation=1):
    envelope = {"version": 1, "id": request_id, "method": method, "params": params or {}}
    if scope is not None:
        envelope["scheduling"] = {"scope": scope, "generation": generation}
    server.input.frames.put((json.dumps(envelope) + "\n").encode("utf-8"))


def receive(server, expected):
    responses = {}
    for _ in expected:
        response = server.output.receive(timeout=3)
        assert response["id"] not in responses, "duplicate worker response"
        responses[response["id"]] = response
    assert set(responses) == set(expected), responses
    return responses


def seal_upload(service, harness):
    content = harness.source.read_bytes()
    token = service.dispatch("begin_reference_upload", {"file_name": "上传参考.wav", "size": len(content)})["token"]
    service.dispatch("append_reference_upload", {
        "token": token, "offset": 0, "data": base64.b64encode(content).decode("ascii")})
    sealed = service.dispatch("seal_reference_upload", {"token": token})
    return token, Path(sealed["path"])


def assert_vector_usable(service, descriptor):
    result = service.search(mode="audio", external_reference=descriptor)
    assert [item["fileName"] for item in result["results"]] == ["metal.wav", "wind.wav"]
    assert result["results"][0]["semanticScore"] == pytest.approx(1)
    assert result["externalReference"]["sha256"] == descriptor["sha256"]
    assert "embedding" not in result["externalReference"]
    assert service.search(session_id=result["sessionId"])["results"] == result["results"]
    return result["results"]


@pytest.mark.parametrize("cancelled_scope", ["reference_preview", "preview"])
def test_worker_running_media_cancellation_preserves_other_preview_and_search(
    reference_service, harness, prepared, audition, monkeypatch, cancelled_scope,
):
    ordinary_entered = threading.Event()
    ordinary_release = threading.Event()
    search_entered = threading.Event()
    search_release = threading.Event()
    original_search = reference_service.search

    def ordinary_preview(**params):
        ordinary_entered.set()
        assert ordinary_release.wait(5), "ordinary preview was not released"
        checkpoint()
        return {"ordinary": True}

    def search(**params):
        search_entered.set()
        assert search_release.wait(5), "search was not released"
        checkpoint()
        return original_search(**params)

    monkeypatch.setattr(reference_service, "preview", ordinary_preview)
    monkeypatch.setattr(reference_service, "search", search)
    audition.release.clear()
    operations = {
        "reference_preview": ("preview_external_reference", {"job_id": prepared["id"]}, audition.entered),
        "preview": ("preview", {}, ordinary_entered),
    }
    unaffected_scope = "preview" if cancelled_scope == "reference_preview" else "reference_preview"
    server = RunningServer(reference_service)
    try:
        method, params, entered = operations[cancelled_scope]
        send(server, "cancelled-media", method, params, cancelled_scope)
        assert entered.wait(3)
        send(server, "query", "search", {"mode": "audio", "external_reference": prepared["reference"]}, "search")
        assert search_entered.wait(3)
        other_method, other_params, _ = operations[unaffected_scope]
        send(server, "other-media", other_method, other_params, unaffected_scope)
        send(server, "cancel", "cancel_request", {"scope": cancelled_scope, "generation": 1})
        receipt = receive(server, {"cancel"})["cancel"]["result"]
        assert receipt == {"scope": cancelled_scope, "generation": 1, "status": "requested"}
        search_release.set()
        query = receive(server, {"query"})["query"]
        assert query["result"]["results"][0]["fileName"] == "metal.wav"
        audition.release.set()
        ordinary_release.set()
        responses = receive(server, {"cancelled-media", "other-media"})
        assert responses["cancelled-media"]["error"]["code"] == "RequestCancelled"
        assert "result" in responses["other-media"]
        assert harness.service.status(prepared["id"]) == prepared
        assert_vector_usable(reference_service, prepared["reference"])
        assert len(harness.session.windows) == 1
        send(server, "stale", method, params, cancelled_scope)
        assert receive(server, {"stale"})["stale"]["error"]["code"] == "RequestCancelled"
        send(server, "fresh", method, params, cancelled_scope, generation=2)
        assert "result" in receive(server, {"fresh"})["fresh"]
    finally:
        audition.release.set()
        ordinary_release.set()
        search_release.set()
        server.close()


@pytest.mark.parametrize("replacement", ["cancel", "supersede"])
def test_worker_queued_reference_cancellation_does_not_cancel_ordinary_preview_or_batch(
    reference_service, prepared, audition, monkeypatch, replacement,
):
    entered = threading.Event()
    release = threading.Event()

    def ordinary_preview(**params):
        entered.set()
        assert release.wait(5), "ordinary preview was not released"
        checkpoint()
        return {"ordinary": True}

    monkeypatch.setattr(reference_service, "preview", ordinary_preview)
    server = RunningServer(reference_service)
    try:
        send(server, "ordinary", "preview", scope="preview")
        assert entered.wait(3)
        send(server, "old-reference", "preview_external_reference", {"job_id": prepared["id"]}, "reference_preview")
        if replacement == "cancel":
            send(server, "cancel", "cancel_request", {"scope": "reference_preview", "generation": 1})
            cancelled = receive(server, {"old-reference", "cancel"})
            assert cancelled["cancel"]["result"]["status"] == "cancelled"
        else:
            send(server, "new-reference", "preview_external_reference", {"job_id": prepared["id"]}, "reference_preview", 2)
            cancelled = receive(server, {"old-reference"})
        assert cancelled["old-reference"]["error"]["code"] == "RequestCancelled"
        assert audition.calls == []
        send(server, "batch", "search", {"mode": "audio", "external_reference": prepared["reference"]}, "batch")
        assert receive(server, {"batch"})["batch"]["result"]["results"][0]["fileName"] == "metal.wav"
        release.set()
        expected = {"ordinary", "new-reference"} if replacement == "supersede" else {"ordinary"}
        assert all("result" in response for response in receive(server, expected).values())
        assert len(audition.calls) == (1 if replacement == "supersede" else 0)
    finally:
        release.set()
        server.close()


@pytest.mark.parametrize("cancel_job", [False, True])
def test_active_upload_release_retains_source_until_real_preparation_copy_finishes(
    reference_service, harness, monkeypatch, cancel_job,
):
    token, source = seal_upload(reference_service, harness)
    source_bytes = source.read_bytes()
    entered = threading.Event()
    release = threading.Event()
    original_copy = reference_preparation._copy_source

    def paused_copy(path, owned, cancellation):
        assert path == source
        entered.set()
        assert release.wait(5), "preparation copy was not released"
        return original_copy(path, owned, cancellation)

    monkeypatch.setattr(reference_preparation, "_copy_source", paused_copy)
    job = reference_service.dispatch("start_reference_upload", {"token": token})
    try:
        assert entered.wait(3)
        receipt = reference_service.dispatch("release_reference_upload", {"token": token})
        assert receipt["pending"] is True
        assert receipt["jobId"] == job["id"]
        assert source.read_bytes() == source_bytes
        with pytest.raises(KeyError):
            reference_service.start_reference_upload(token)
        assert source.exists()
        if cancel_job:
            reference_service.cancel_external_reference(job["id"])
    finally:
        release.set()
        completed = wait_done(harness.service, job)
    assert completed["state"] == ("cancelled" if cancel_job else "completed"), completed
    next_token = reference_service.begin_reference_upload("next.wav", 1)["token"]
    assert not source.exists(), "terminal released source was not reaped by the next store operation"
    reference_service.release_reference_upload(next_token)
    assert harness.source.read_bytes() == source_bytes


def test_lost_start_release_receipt_identifies_only_its_active_job_for_frontend_cleanup(
    reference_service, harness,
):
    token, source = seal_upload(reference_service, harness)
    harness.session.release.clear()
    job = reference_service.dispatch("start_reference_upload", {"token": token})
    try:
        assert harness.session.entered.wait(3)
        receipt = reference_service.dispatch("release_reference_upload", {"token": token})
        assert source.exists(), "release must not erase an active preparation input"
        assert type(receipt.get("pending")) is bool, (
            "reference-input.ts releaseUpload rejects this real release receipt: " + repr(receipt))
        assert receipt["pending"] is True
        assert receipt.get("jobId") == job["id"], "lost-start cleanup cannot discover its own cancellation target"
    finally:
        reference_service.cancel_external_reference(job["id"])
        harness.session.release.set()
        assert wait_done(harness.service, job)["state"] == "cancelled"
        reference_service.reference_uploads.close()


def test_unclaimed_upload_release_never_borrows_an_unrelated_active_job(reference_service, harness):
    token, source = seal_upload(reference_service, harness)
    harness.session.release.clear()
    unrelated = reference_service.start_external_reference(str(harness.source))
    try:
        assert harness.session.entered.wait(3)
        receipt = reference_service.release_reference_upload(token)
        assert receipt["released"] is True and receipt["pending"] is False
        assert receipt.get("jobId") is None
        assert not source.exists()
        status = reference_service.external_reference_status(unrelated["id"])
        assert status["state"] == "running" and not status.get("cancelRequested", False)
    finally:
        harness.session.release.set()
        completed = wait_done(harness.service, unrelated)
    assert completed["state"] == "completed", completed
    assert_vector_usable(reference_service, completed["reference"])


@pytest.mark.parametrize("failure", ["source-missing", "source-changed", "decoder-error"])
def test_actual_audition_failure_preserves_descriptor_and_vector_search(
    reference_service, harness, prepared, audition, failure,
):
    descriptor = copy.deepcopy(prepared["reference"])
    expected = assert_vector_usable(reference_service, descriptor)
    if failure == "source-missing":
        harness.source.unlink()
        error_type, message = FileNotFoundError, None
    elif failure == "source-changed":
        harness.source.write_bytes(b"changed synthetic reference")
        error_type, message = ValueError, "SHA256 changed"
    else:
        audition.failure = RuntimeError("deterministic audition decoder failure")
        error_type, message = RuntimeError, "deterministic audition decoder failure"
    with pytest.raises(error_type, match=message):
        reference_service.dispatch("preview_external_reference", {"job_id": prepared["id"]})
    assert harness.service.status(prepared["id"]) == prepared
    assert assert_vector_usable(reference_service, descriptor) == expected
    assert len(harness.session.windows) == 1
    assert len(audition.calls) == (1 if failure == "decoder-error" else 0)
    preview_root = reference_service.data_root / "cache" / "previews"
    assert not list(preview_root.rglob("audio.wav"))
    assert not list(preview_root.rglob(".stage-*"))


@pytest.mark.parametrize("stale", ["unknown", "evicted"])
def test_stale_preview_job_fails_closed_without_invalidating_saved_vector(
    reference_service, harness, prepared, audition, monkeypatch, stale,
):
    descriptor = copy.deepcopy(prepared["reference"])
    if stale == "evicted":
        monkeypatch.setattr(reference_preparation, "COMPLETED_CAPACITY", 1)
        replacement = wait_done(harness.service, reference_service.start_external_reference(str(harness.source)))
        assert replacement["state"] == "completed"
        assert prepared["id"] not in harness.service._sources
        job_id = prepared["id"]
    else:
        job_id = "no-retained-job"
    with pytest.raises(KeyError):
        reference_service.preview_external_reference(job_id)
    assert reference_service.reference_previews is None
    assert audition.calls == []
    assert_vector_usable(reference_service, descriptor)
    assert len(harness.session.windows) == 1


class ObservedLock:
    def __init__(self, lock):
        self.lock = lock
        self.close_attempted = threading.Event()
        self.attempts = queue.Queue()

    def __enter__(self):
        self.attempts.put(threading.get_ident())
        if threading.current_thread().name == "reference-review-close":
            self.close_attempted.set()
        return self.lock.__enter__()

    def __exit__(self, *args):
        return self.lock.__exit__(*args)


def test_contending_upload_initializers_share_one_actual_recovery_owner(service, monkeypatch):
    release = threading.Event()
    created = []
    lock = ObservedLock(service._reference_lock)
    monkeypatch.setattr(service, "_reference_lock", lock)
    constructor = reference_upload.ReferenceUploads

    def construct(*args, **kwargs):
        instance = constructor(*args, **kwargs)
        created.append(instance)
        assert release.wait(5), "upload initialization was not released"
        return instance

    monkeypatch.setattr(reference_upload, "ReferenceUploads", construct)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(service._reference_upload_store) for _ in range(8)]
        try:
            callers = {lock.attempts.get(timeout=3) for _ in range(8)}
            assert len(callers) == 8
        finally:
            release.set()
        results = [future.result(timeout=3) for future in futures]
    assert len(created) == 1
    assert all(instance is created[0] for instance in results)
    token = results[0].begin("one-owner.wav", 1)["token"]
    assert results[-1].release(token)["pending"] is False


@pytest.mark.parametrize("owner", ["preparation", "uploads"])
def test_close_waits_for_lazy_constructor_then_closes_exactly_that_owner(service, harness, monkeypatch, owner):
    entered = threading.Event()
    release = threading.Event()
    created = []
    errors = []
    lock = ObservedLock(service._reference_lock)
    monkeypatch.setattr(service, "_reference_lock", lock)
    module, name, getter = (
        (reference_preparation, "ReferencePreparation", service._reference_preparer)
        if owner == "preparation"
        else (reference_upload, "ReferenceUploads", service._reference_upload_store)
    )
    constructor = getattr(module, name)

    def construct(*args, **kwargs):
        instance = constructor(*args, **kwargs)
        created.append(instance)
        entered.set()
        assert release.wait(5), "lazy constructor was not released"
        return instance

    def close():
        try:
            service.close()
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(module, name, construct)
    closer = threading.Thread(target=close, name="reference-review-close", daemon=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(getter)
        try:
            assert entered.wait(3)
            closer.start()
            assert lock.close_attempted.wait(3)
        finally:
            release.set()
        assert future.result(timeout=3) is created[0]
        closer.join(timeout=5)
    assert not closer.is_alive(), "close/lazy-init deadlock"
    assert errors == []
    assert len(created) == 1 and created[0]._closed is True
    with pytest.raises(RuntimeError, match="closed"):
        getter()
    assert len(created) == 1


def test_close_between_preview_source_lookup_and_lazy_cache_init_cannot_resurrect_cache(
    reference_service, harness, prepared, audition, monkeypatch,
):
    entered = threading.Event()
    release = threading.Event()
    original_lookup = harness.service.source_for_preview

    def lookup(job_id):
        identity = original_lookup(job_id)
        entered.set()
        assert release.wait(5), "private lookup was not released"
        return identity

    monkeypatch.setattr(harness.service, "source_for_preview", lookup)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(reference_service.preview_external_reference, prepared["id"])
        try:
            assert entered.wait(3)
            reference_service.close()
        finally:
            release.set()
        with pytest.raises(RuntimeError, match="closed"):
            future.result(timeout=3)
    assert reference_service.reference_previews is None
    assert audition.calls == []
    assert harness.service.status(prepared["id"]) == prepared


def test_close_during_uploaded_inference_defers_source_cleanup_until_terminal(reference_service, harness, monkeypatch):
    token, source = seal_upload(reference_service, harness)
    harness.session.release.clear()
    job = reference_service.start_reference_upload(token)
    assert harness.session.entered.wait(3)
    worker = harness.service._worker
    joined = []
    original_join = worker.join

    def bounded_join(timeout=None):
        joined.append(timeout)

    monkeypatch.setattr(worker, "join", bounded_join)
    try:
        reference_service.close()
        assert joined == [2]
        assert harness.service._cancel.is_set()
        assert source.exists(), "bounded close deleted input underneath active inference"
        with pytest.raises(RuntimeError, match="closed"):
            reference_service.start_reference_upload(token)
    finally:
        harness.session.release.set()
        completed = wait_done(harness.service, job)
        original_join(timeout=3)
        reference_service.reference_uploads.close()
    assert completed["state"] == "cancelled"
    assert not source.exists()
    assert not worker.is_alive()

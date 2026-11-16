from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import subprocess
import sys
import threading
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest


CHUNK_BYTES = 196608
MAX_BYTES = 30 * 1024**2


def module():
    name = "sfx_model_kit.reference_upload"
    assert importlib.util.find_spec(name) is not None, "bounded reference upload module is missing"
    return importlib.import_module(name)


def encoded(value):
    return base64.b64encode(value).decode("ascii")


def test_module_exposes_bounded_reference_upload_api():
    assert all(callable(getattr(module().ReferenceUploads, method, None)) for method in (
        "begin", "append", "seal", "start", "release", "close",
    ))


@pytest.fixture
def harness(tmp_path):
    if os.name == "nt":
        assert tmp_path.drive.lower() == "e:"
    state = SimpleNamespace(root=tmp_path / "data", now=100.0, jobs={}, calls=[])

    def status(job_id):
        return dict(state.jobs[job_id])

    def starter(path, display_name):
        assert Path(path).is_file()
        job = {"id": f"job-{len(state.calls)}", "state": "queued", "fileName": display_name}
        state.calls.append((path, display_name))
        state.jobs[job["id"]] = job
        return dict(job)

    state.status = status
    state.starter = starter
    state.store = module().ReferenceUploads(
        state.root, job_status=status, monotonic=lambda: state.now,
    )
    yield state
    try:
        state.store.close()
    except (OSError, RuntimeError):
        pass


def sealed(harness, content=b"reference bytes", name="original sound.WAV"):
    begun = harness.store.begin(name, len(content))
    for offset in range(0, len(content), CHUNK_BYTES):
        harness.store.append(begun["token"], offset, encoded(content[offset:offset + CHUNK_BYTES]))
    return harness.store.seal(begun["token"])


def input_paths(root):
    return list(root.glob("cache/reference-uploads/*/input.*"))


def test_complete_upload_is_bounded_fsynced_hashed_and_uses_original_display_name(harness, monkeypatch):
    upload = module()
    content = bytes(range(256)) * 1000
    begun = harness.store.begin("中文 layer 音效.WAV", len(content))
    assert set(begun) == {"token", "fileName", "size", "chunkBytes"}
    assert begun["fileName"] == "中文 layer 音效.WAV"
    assert begun["size"] == len(content)
    assert begun["chunkBytes"] == CHUNK_BYTES
    fsyncs = []
    original_fsync = upload.os.fsync

    def fsync(descriptor):
        fsyncs.append(descriptor)
        return original_fsync(descriptor)

    monkeypatch.setattr(upload.os, "fsync", fsync)
    assert harness.store.append(begun["token"], 0, encoded(content[:CHUNK_BYTES])) == {
        "token": begun["token"], "offset": CHUNK_BYTES,
    }
    harness.store.append(begun["token"], CHUNK_BYTES, encoded(content[CHUNK_BYTES:]))
    assert fsyncs == []
    descriptor = harness.store.seal(begun["token"])
    assert fsyncs
    assert set(descriptor) == {"token", "path", "fileName", "size", "sha256"}
    assert descriptor["sha256"] == hashlib.sha256(content).hexdigest()
    path = Path(descriptor["path"])
    assert path.name == "input.wav"
    assert path.is_relative_to(harness.root / "cache" / "reference-uploads")
    assert path.read_bytes() == content
    assert harness.store.seal(begun["token"]) == descriptor
    descriptor["path"] = "D:\\foreign.wav"
    assert harness.store.seal(begun["token"])["path"] == str(path)
    job = harness.store.start(begun["token"], harness.starter)
    assert harness.calls == [(str(path), "中文 layer 音效.WAV")]
    harness.jobs[job["id"]]["state"] = "completed"
    assert harness.store.start(begun["token"], harness.starter)["state"] == "completed"
    assert len(harness.calls) == 1


@pytest.mark.parametrize("name", [
    None, True, 42, "", "clip.txt", "clip.wav.exe", "..\\clip.wav", "../clip.wav",
    "E:\\clip.wav", "\\\\server\\clip.wav", "file:///clip.wav", "clip.wav:stream",
    "bad\x00.wav", "bad\n.wav", "bad\x7f.wav", "bad\ud800.wav", "clip?.wav", "clip*.wav",
    "clip|.wav", 'clip".wav', "clip<.wav", "clip>.wav", "clip.wav ", "clip.wav.",
    "CON.wav", "NUL.wav", "COM1.wav", "LPT¹.wav", "CONIN$.wav", "CLOCK$.wav",
    ".wav", " ", "a" * 252 + ".wav",
])
def test_rejects_invalid_leaf_display_names_without_creating_input(harness, name):
    with pytest.raises(ValueError):
        harness.store.begin(name, 1)
    assert input_paths(harness.root) == []


@pytest.mark.parametrize("suffix", ["wav", "MP3", "flac", "aif", "AIFF", "ogg"])
def test_six_suffixes_and_long_valid_display_name_are_not_path_authority(harness, suffix):
    name = "长" * 100 + "." + suffix
    descriptor = sealed(harness, name=name)
    assert Path(descriptor["path"]).name == "input." + suffix.lower()
    assert descriptor["fileName"] == name


@pytest.mark.parametrize("size", [None, True, False, "1", 0, -1, 1.5, float("nan"), float("inf"), MAX_BYTES + 1])
def test_declared_size_is_a_strict_nonempty_bounded_integer(harness, size):
    with pytest.raises(ValueError):
        harness.store.begin("clip.wav", size)
    assert input_paths(harness.root) == []


@pytest.mark.parametrize("kwargs", [
    {"max_uploads": 0}, {"max_uploads": 5}, {"max_uploads": True}, {"max_uploads": "4"},
    {"ttl_seconds": 0}, {"ttl_seconds": -1}, {"ttl_seconds": True},
    {"ttl_seconds": float("nan")}, {"ttl_seconds": float("inf")},
])
def test_configuration_cannot_weaken_bounds(tmp_path, kwargs):
    with pytest.raises(ValueError):
        module().ReferenceUploads(tmp_path / "data", job_status=lambda job: None, **kwargs)


def test_exact_four_by_thirty_mib_bound_and_explicit_release_reopens_capacity(harness):
    tokens = [harness.store.begin(f"clip-{number}.wav", MAX_BYTES)["token"] for number in range(4)]
    content = b"x" * CHUNK_BYTES
    for token in tokens:
        for offset in range(0, MAX_BYTES, CHUNK_BYTES):
            harness.store.append(token, offset, encoded(content))
        assert harness.store.seal(token)["size"] == MAX_BYTES
    assert sum(path.stat().st_size for path in input_paths(harness.root)) == 4 * MAX_BYTES
    with pytest.raises(RuntimeError, match="capacity|limit|uploads"):
        harness.store.begin("fifth.wav", 1)
    harness.store.release(tokens[0])
    harness.store.begin("replacement.wav", 1)


@pytest.mark.parametrize("data", [
    None, [], 42, b"YQ==", "", " YQ==", "YQ==\n", "YQ", "YQ===", "YQ==Yg==",
    "YQ--", "!!!!", "é", "YR==", pytest.param(encoded(b"a" * (CHUNK_BYTES + 1)), id="over-chunk-limit"),
])
def test_chunks_require_canonical_strict_bounded_base64(harness, data):
    token = harness.store.begin("clip.wav", MAX_BYTES)["token"]
    with pytest.raises(ValueError):
        harness.store.append(token, 0, data)
    assert input_paths(harness.root)[0].stat().st_size == 0


@pytest.mark.parametrize("offset", [None, True, "0", -1, 0.0, float("nan"), 1])
def test_append_requires_exact_integer_next_offset(harness, offset):
    token = harness.store.begin("clip.wav", 2)["token"]
    with pytest.raises(ValueError):
        harness.store.append(token, offset, encoded(b"a"))


def test_chunk_retry_checks_original_boundaries_and_bytes_without_duplicate_append(harness):
    token = harness.store.begin("clip.wav", 9)["token"]
    harness.store.append(token, 0, encoded(b"abc"))
    harness.store.append(token, 3, encoded(b"def"))
    assert harness.store.append(token, 0, encoded(b"abc"))["offset"] == 6
    for offset, content in [(0, b"abd"), (0, b"abcdef"), (1, b"bc"), (3, b"de"), (5, b"fg"), (7, b"h")]:
        with pytest.raises(ValueError):
            harness.store.append(token, offset, encoded(content))
    harness.store.append(token, 6, encoded(b"ghi"))
    with pytest.raises(ValueError):
        harness.store.append(token, 9, encoded(b"j"))
    descriptor = harness.store.seal(token)
    assert Path(descriptor["path"]).read_bytes() == b"abcdefghi"
    with pytest.raises(ValueError):
        harness.store.append(token, 0, encoded(b"abc"))


def test_incomplete_seal_and_unsealed_start_are_rejected(harness):
    token = harness.store.begin("clip.wav", 3)["token"]
    harness.store.append(token, 0, encoded(b"ab"))
    with pytest.raises(ValueError):
        harness.store.seal(token)
    with pytest.raises(ValueError):
        harness.store.start(token, harness.starter)
    assert harness.calls == []


def test_starter_admission_failure_leaves_sealed_source_retryable(harness):
    descriptor = sealed(harness)

    def busy(path, display_name):
        raise RuntimeError("job queue busy")

    with pytest.raises(RuntimeError, match="job queue busy"):
        harness.store.start(descriptor["token"], busy)
    assert harness.store.seal(descriptor["token"]) == descriptor
    job = harness.store.start(descriptor["token"], harness.starter)
    assert job["fileName"] == descriptor["fileName"]
    assert len(harness.calls) == 1


def test_concurrent_starts_admit_only_one_job(harness):
    descriptor = sealed(harness)
    with ThreadPoolExecutor(max_workers=8) as callers:
        jobs = list(callers.map(lambda _: harness.store.start(descriptor["token"], harness.starter), range(24)))
    assert {job["id"] for job in jobs} == {"job-0"}
    assert len(harness.calls) == 1


@pytest.mark.parametrize("state", ["queued", "running", "completed", "failed", "cancelled"])
def test_claimed_source_survives_idle_ttl_until_explicit_release_or_eviction(harness, state):
    descriptor = sealed(harness)
    job = harness.store.start(descriptor["token"], harness.starter)
    harness.jobs[job["id"]]["state"] = state
    harness.now += 10000
    assert harness.store.start(descriptor["token"], harness.starter)["state"] == state
    assert Path(descriptor["path"]).exists()
    del harness.jobs[job["id"]]
    harness.store.begin("next.wav", 1)
    assert not Path(descriptor["path"]).exists()
    with pytest.raises(KeyError):
        harness.store.start(descriptor["token"], harness.starter)


def test_cancellation_request_is_not_terminal_and_deferred_release_rechecks_on_operations(harness):
    descriptor = sealed(harness)
    job = harness.store.start(descriptor["token"], harness.starter)
    harness.jobs[job["id"]].update(state="running", cancelRequested=True)
    result = harness.store.release(descriptor["token"])
    assert result == {"released": True, "pending": True, "jobId": job["id"]}
    harness.now += 10000
    trigger = harness.store.begin("next.wav", 1)["token"]
    assert Path(descriptor["path"]).read_bytes() == b"reference bytes"
    with pytest.raises(KeyError):
        harness.store.start(descriptor["token"], harness.starter)
    harness.jobs[job["id"]]["state"] = "cancelled"
    harness.store.append(trigger, 0, encoded(b"a"))
    assert not Path(descriptor["path"]).exists()


@pytest.mark.parametrize("state", ["completed", "failed", "cancelled"])
def test_release_terminal_claim_removes_source_immediately(harness, state):
    descriptor = sealed(harness)
    job = harness.store.start(descriptor["token"], harness.starter)
    harness.jobs[job["id"]]["state"] = state
    assert harness.store.release(descriptor["token"]) == {
        "released": True, "pending": False, "jobId": job["id"],
    }
    assert not Path(descriptor["path"]).exists()


@pytest.mark.parametrize("seal_first", [False, True])
def test_unclaimed_idle_expiry_and_released_tokens_fail_closed(harness, seal_first):
    token = harness.store.begin("clip.wav", 1)["token"]
    harness.store.append(token, 0, encoded(b"a"))
    if seal_first:
        harness.store.seal(token)
    harness.now += 299
    assert input_paths(harness.root)
    harness.now += 1
    with pytest.raises(KeyError):
        harness.store.seal(token)
    assert input_paths(harness.root) == []
    next_token = harness.store.begin("next.wav", 1)["token"]
    harness.store.release(next_token)
    for invalid in [token, next_token, "../clip.wav", None, [], 12]:
        with pytest.raises(KeyError):
            harness.store.release(invalid)


def test_close_cleans_unclaimed_and_terminal_but_retains_active_for_next_exclusive_owner(harness):
    harness.store.begin("partial.wav", 4)
    unclaimed = sealed(harness)
    terminal = sealed(harness)
    terminal_job = harness.store.start(terminal["token"], harness.starter)
    harness.jobs[terminal_job["id"]]["state"] = "completed"
    active = sealed(harness)
    harness.store.start(active["token"], harness.starter)
    harness.store.close()
    assert not Path(unclaimed["path"]).exists()
    assert not Path(terminal["path"]).exists()
    assert input_paths(harness.root) == [Path(active["path"])]
    with pytest.raises(RuntimeError, match="closed"):
        harness.store.begin("next.wav", 1)
    restarted = module().ReferenceUploads(harness.root, job_status=lambda job: None)
    assert not Path(active["path"]).exists()
    with pytest.raises(KeyError):
        restarted.seal(active["token"])
    restarted.close()


@pytest.mark.parametrize("operation", ["seal", "start"])
def test_disk_hash_not_just_uploaded_hash_detects_same_size_mutation(harness, operation):
    descriptor = sealed(harness, b"original")
    path = Path(descriptor["path"])
    before = path.stat()
    path.write_bytes(b"mutated!")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises((ValueError, RuntimeError), match="changed|hash|identity"):
        if operation == "seal":
            harness.store.seal(descriptor["token"])
        else:
            harness.store.start(descriptor["token"], harness.starter)
    assert harness.calls == []


def test_live_source_replacement_is_never_started_or_deleted(harness):
    descriptor = sealed(harness)
    path = Path(descriptor["path"])
    path.rename(path.with_name("moved-original.wav"))
    path.write_bytes(b"foreign source")
    with pytest.raises((ValueError, RuntimeError)):
        harness.store.start(descriptor["token"], harness.starter)
    with pytest.raises((ValueError, RuntimeError)):
        harness.store.release(descriptor["token"])
    assert path.read_bytes() == b"foreign source"
    assert harness.calls == []


def test_live_directory_replacement_refuses_cleanup(harness):
    descriptor = sealed(harness)
    path = Path(descriptor["path"])
    moved = path.parent.with_name("moved-original-directory")
    path.parent.rename(moved)
    path.parent.mkdir()
    path.write_bytes(b"foreign directory")
    with pytest.raises(RuntimeError):
        harness.store.release(descriptor["token"])
    assert path.read_bytes() == b"foreign directory"
    assert (moved / path.name).read_bytes() == b"reference bytes"


def test_crashed_process_uploads_are_recovered_but_old_tokens_fail_closed(tmp_path):
    root = tmp_path / "crash-data"
    program = "\n".join([
        "import base64, json, os, sys",
        "from sfx_model_kit.reference_upload import ReferenceUploads",
        "store = ReferenceUploads(sys.argv[1], job_status=lambda job: None)",
        "partial = store.begin('partial.wav', 9)",
        "store.append(partial['token'], 0, base64.b64encode(b'part').decode())",
        "ready = store.begin('ready.wav', 4)",
        "store.append(ready['token'], 0, base64.b64encode(b'done').decode())",
        "print(json.dumps([partial, store.seal(ready['token'])]), flush=True)",
        "os._exit(17)",
    ])
    result = subprocess.run(
        [sys.executable, "-c", program, str(root)], capture_output=True, text=True,
        encoding="utf-8", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 17, result.stderr
    descriptors = json.loads(result.stdout)
    assert len(input_paths(root)) == 2
    restarted = module().ReferenceUploads(root, job_status=lambda job: None)
    assert input_paths(root) == []
    for descriptor in descriptors:
        with pytest.raises(KeyError):
            restarted.seal(descriptor["token"])
    restarted.close()


@pytest.mark.parametrize("replacement", ["source", "directory", "marker", "invalid_marker", "extra_file"])
def test_restart_does_not_reclaim_foreign_or_unverifiable_objects(harness, replacement):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)
    harness.store.close()
    path = Path(descriptor["path"])
    marker = path.parent / ".owner.json"
    if replacement == "source":
        path.rename(path.with_name("original.wav"))
        path.write_bytes(b"foreign")
    elif replacement == "directory":
        previous = path.parent.with_name("previous-directory")
        path.parent.rename(previous)
        path.parent.mkdir()
        path.write_bytes(b"foreign")
        marker.write_bytes((previous / ".owner.json").read_bytes())
    elif replacement == "marker":
        previous = marker.with_name("previous-marker")
        marker.rename(previous)
        marker.write_bytes(previous.read_bytes())
    elif replacement == "invalid_marker":
        marker.write_text('{"version": 1, "source": "../../foreign.wav"}', encoding="utf-8")
    else:
        (path.parent / "foreign.txt").write_bytes(b"foreign")
    before = path.read_bytes()
    restarted = module().ReferenceUploads(harness.root, job_status=lambda job: None)
    assert path.read_bytes() == before
    with pytest.raises(KeyError):
        restarted.seal(descriptor["token"])
    restarted.close()
    assert path.read_bytes() == before


def test_hardlinked_input_is_not_deleted_or_written(harness):
    descriptor = sealed(harness)
    path = Path(descriptor["path"])
    linked = harness.root.parent / "foreign-hardlink.wav"
    os.link(path, linked)
    with pytest.raises((ValueError, RuntimeError)):
        harness.store.release(descriptor["token"])
    assert path.read_bytes() == linked.read_bytes() == b"reference bytes"


@pytest.mark.skipif(os.name != "nt", reason="Windows local-path policy")
@pytest.mark.parametrize("root", [r"\\server\share\uploads", "relative", "E:\\cache\\..\\escape"])
def test_network_or_noncanonical_roots_rejected_before_writing(root):
    with pytest.raises(ValueError):
        module().ReferenceUploads(root, job_status=lambda job: None)


def test_unclaimed_release_shape_and_claim_ids_never_cross_tokens(harness):
    descriptor = sealed(harness)
    claimed = sealed(harness)
    job = harness.store.start(claimed["token"], harness.starter)
    assert harness.store.release(descriptor["token"]) == {"released": True, "pending": False}
    assert harness.store.release(claimed["token"]) == {
        "released": True, "pending": True, "jobId": job["id"],
    }
    with pytest.raises(KeyError):
        harness.store.release(claimed["token"])


@pytest.mark.parametrize("status", [None, {}, {"id": "other", "state": "completed"},
                                     {"id": "job-0", "state": []}, {"id": "job-0", "state": "unknown"}])
def test_unreliable_status_retains_claim_conservatively(harness, monkeypatch, status):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)
    monkeypatch.setattr(harness.store, "_job_status", lambda job: status)
    assert harness.store.release(descriptor["token"])["pending"] is True
    harness.store.close()
    assert Path(descriptor["path"]).exists()


def test_status_exception_is_not_eviction_and_repeated_start_propagates_it(harness, monkeypatch):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)

    def unavailable(job_id):
        raise RuntimeError("status temporarily unavailable")

    monkeypatch.setattr(harness.store, "_job_status", unavailable)
    with pytest.raises(RuntimeError, match="temporarily unavailable"):
        harness.store.start(descriptor["token"], harness.starter)
    harness.now += 9999
    assert harness.store.release(descriptor["token"])["pending"] is True
    harness.store.close()
    assert Path(descriptor["path"]).exists()
    assert len(harness.calls) == 1


def test_partial_write_failure_rolls_back_for_identical_retry(harness, monkeypatch):
    upload = module()
    token = harness.store.begin("clip.wav", 3)["token"]

    def interrupted(descriptor, content):
        os.write(descriptor, content[:1])
        raise OSError("simulated partial write")

    with monkeypatch.context() as patch:
        patch.setattr(upload, "_write_all", interrupted)
        with pytest.raises(OSError, match="partial write"):
            harness.store.append(token, 0, encoded(b"abc"))
    assert input_paths(harness.root)[0].stat().st_size == 0
    harness.store.append(token, 0, encoded(b"abc"))
    assert harness.store.seal(token)["sha256"] == hashlib.sha256(b"abc").hexdigest()


def test_failed_write_rollback_still_allows_explicit_release(harness, monkeypatch):
    upload = module()
    token = harness.store.begin("clip.wav", 3)["token"]

    def interrupted(descriptor, content):
        os.write(descriptor, content[:1])
        raise OSError("simulated partial write")

    def rollback_failed(descriptor, size):
        raise OSError("simulated rollback failure")

    with monkeypatch.context() as patch:
        patch.setattr(upload, "_write_all", interrupted)
        patch.setattr(upload.os, "ftruncate", rollback_failed)
        with pytest.raises(OSError, match="partial write"):
            harness.store.append(token, 0, encoded(b"abc"))
    assert harness.store.release(token) == {"released": True, "pending": False}
    assert input_paths(harness.root) == []


def test_close_attempts_other_safe_cleanup_even_if_one_source_was_replaced(harness):
    replaced = sealed(harness)
    untouched = sealed(harness)
    path = Path(replaced["path"])
    path.rename(path.with_name("previous.wav"))
    path.write_bytes(b"foreign replacement")
    with pytest.raises((OSError, RuntimeError)):
        harness.store.close()
    assert path.read_bytes() == b"foreign replacement"
    assert not Path(untouched["path"]).exists()


def test_failed_fsync_does_not_publish_a_seal_or_admit_a_job(harness, monkeypatch):
    token = harness.store.begin("clip.wav", 3)["token"]
    harness.store.append(token, 0, encoded(b"abc"))

    def failed(descriptor):
        raise OSError("fsync failed")

    with monkeypatch.context() as patch:
        patch.setattr(module().os, "fsync", failed)
        with pytest.raises(OSError, match="fsync failed"):
            harness.store.seal(token)
    with pytest.raises(ValueError):
        harness.store.start(token, harness.starter)
    assert harness.store.seal(token)["sha256"] == hashlib.sha256(b"abc").hexdigest()


def test_reentrant_start_is_rejected_and_callback_release_is_deferred(harness):
    descriptor = sealed(harness)
    release_result = []

    def starter(path, display_name):
        with pytest.raises(RuntimeError, match="progress"):
            harness.store.start(descriptor["token"], harness.starter)
        release_result.append(harness.store.release(descriptor["token"]))
        assert Path(path).exists()
        return harness.starter(path, display_name)

    job = harness.store.start(descriptor["token"], starter)
    assert release_result == [{"released": True, "pending": True}]
    harness.jobs[job["id"]]["state"] = "completed"
    harness.store.begin("next.wav", 1)
    assert not Path(descriptor["path"]).exists()


def test_invalid_starter_result_does_not_allow_duplicate_jobs_or_unsafe_cleanup(harness):
    descriptor = sealed(harness)
    calls = []

    def malformed(path, display_name):
        calls.append(path)
        return {"state": "running"}

    with pytest.raises(RuntimeError, match="job id"):
        harness.store.start(descriptor["token"], malformed)
    with pytest.raises(RuntimeError, match="uncertain"):
        harness.store.start(descriptor["token"], malformed)
    assert harness.store.release(descriptor["token"])["pending"] is True
    harness.store.close()
    assert Path(descriptor["path"]).exists()
    assert len(calls) == 1


def test_real_preparation_cancellation_keeps_source_until_worker_acknowledges(tmp_path, monkeypatch):
    from sfx_model_kit import reference_preparation

    root = tmp_path / "real-cancellation"
    service = reference_preparation.ReferencePreparation(root, tmp_path / "unused-models")
    uploads = module().ReferenceUploads(root, job_status=service.status)
    entered = threading.Event()
    proceed = threading.Event()
    original_copy = reference_preparation._copy_source

    def blocked_copy(source, owned, cancel):
        entered.set()
        assert proceed.wait(10)
        return original_copy(source, owned, cancel)

    monkeypatch.setattr(reference_preparation, "_copy_source", blocked_copy)
    token = uploads.begin("cancellable.wav", 4)["token"]
    uploads.append(token, 0, encoded(b"data"))
    descriptor = uploads.seal(token)
    try:
        job = uploads.start(token, lambda path, display_name: service.start(path))
        assert entered.wait(5)
        assert service.cancel(job["id"])["cancelRequested"] is True
        assert uploads.release(token) == {"released": True, "pending": True, "jobId": job["id"]}
        trigger = uploads.begin("another.wav", 1)["token"]
        assert Path(descriptor["path"]).read_bytes() == b"data"
        proceed.set()
        service._worker.join(timeout=5)
        assert service.status(job["id"])["state"] == "cancelled"
        uploads.append(trigger, 0, encoded(b"a"))
        assert not Path(descriptor["path"]).exists()
    finally:
        proceed.set()
        service.close()
        uploads.close()


def directory_link(target, link):
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_linked_cache_ancestor_is_rejected_without_touching_target(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "source.wav").write_bytes(b"source")
    directory_link(foreign, root / "cache")
    with pytest.raises((RuntimeError, OSError)):
        module().ReferenceUploads(root, job_status=lambda job: None)
    assert list(foreign.iterdir()) == [foreign / "source.wav"]
    assert (foreign / "source.wav").read_bytes() == b"source"


def test_recovery_never_follows_replaced_upload_directory_link(harness):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)
    harness.store.close()
    path = Path(descriptor["path"])
    previous = path.parent.with_name("previous-upload")
    assert path.parent.resolve().is_relative_to(harness.root)
    assert previous.resolve().is_relative_to(harness.root)
    path.parent.rename(previous)
    directory_link(previous, path.parent)
    restarted = module().ReferenceUploads(harness.root, job_status=lambda job: None)
    assert path.read_bytes() == b"reference bytes"
    assert (previous / path.name).read_bytes() == b"reference bytes"
    restarted.close()
    assert path.parent.is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Windows handle-pinned deletion")
def test_cleanup_pins_source_and_ancestor_against_replacement_at_delete_boundary(harness, monkeypatch):
    descriptor = sealed(harness)
    path = Path(descriptor["path"])
    original_delete = module()._delete_handle
    attempted = []

    def race_attempt(target, handle, *, directory=False):
        if target == path:
            with pytest.raises(OSError):
                path.rename(path.with_name("replacement-attempt.wav"))
            with pytest.raises(OSError):
                path.parent.rename(path.parent.with_name("directory-attempt"))
            with pytest.raises(OSError):
                harness.root.rename(harness.root.with_name("root-attempt"))
            attempted.append(target)
        return original_delete(target, handle, directory=directory)

    monkeypatch.setattr(module(), "_delete_handle", race_attempt)
    assert harness.store.release(descriptor["token"]) == {"released": True, "pending": False}
    assert attempted == [path]
    assert not path.exists()


def test_oversized_display_name_rejected_before_unbounded_unicode_conversion(harness):
    oversized = "x" * 1000000 + ".wav"
    tracemalloc.start()
    try:
        with pytest.raises(ValueError):
            harness.store.begin(oversized, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 250000


def test_first_seal_reads_back_disk_instead_of_trusting_stream_digest(harness):
    token = harness.store.begin("clip.wav", 4)["token"]
    harness.store.append(token, 0, encoded(b"good"))
    path = input_paths(harness.root)[0]
    before = path.stat()
    path.write_bytes(b"evil")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(RuntimeError, match="hash"):
        harness.store.seal(token)


@pytest.mark.parametrize("restart", [False, True])
def test_source_identity_alone_prevents_deleting_replacement_without_extra_entries(harness, restart):
    descriptor = sealed(harness)
    path = Path(descriptor["path"])
    if restart:
        harness.store.start(descriptor["token"], harness.starter)
        harness.store.close()
    original = harness.root / "original-kept.wav"
    path.rename(original)
    path.write_bytes(b"foreign with same leaf name")
    if restart:
        restarted = module().ReferenceUploads(harness.root, job_status=lambda job: None)
        restarted.close()
    else:
        with pytest.raises(RuntimeError, match="identity"):
            harness.store.release(descriptor["token"])
    assert path.read_bytes() == b"foreign with same leaf name"
    assert original.read_bytes() == b"reference bytes"


@pytest.mark.parametrize("replacement", ["marker", "root"])
def test_restart_refuses_private_root_or_marker_identity_replacement(harness, replacement):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)
    harness.store.close()
    root = harness.root / "cache" / "reference-uploads"
    marker = root / ".owner.json"
    if replacement == "marker":
        previous = harness.root / "previous-root-marker"
        marker.rename(previous)
        marker.write_bytes(previous.read_bytes())
    else:
        previous = harness.root / "previous-upload-root"
        assert root.resolve().is_relative_to(harness.root)
        assert previous.resolve().is_relative_to(harness.root)
        root.rename(previous)
        root.mkdir()
        marker.write_bytes((previous / ".owner.json").read_bytes())
    before = marker.read_bytes()
    with pytest.raises(RuntimeError, match="root"):
        module().ReferenceUploads(harness.root, job_status=lambda job: None)
    assert marker.read_bytes() == before


def test_recovery_remnants_consume_slots_and_never_authorize_foreign_deletion(harness):
    descriptor = sealed(harness)
    harness.store.start(descriptor["token"], harness.starter)
    harness.store.close()
    path = Path(descriptor["path"])
    (path.parent / ".owner.json").write_text("broken marker", encoding="utf-8")
    restarted = module().ReferenceUploads(harness.root, job_status=lambda job: None)
    for number in range(3):
        restarted.begin(f"clip-{number}.wav", MAX_BYTES)
    with pytest.raises(RuntimeError, match="capacity"):
        restarted.begin("fifth.wav", 1)
    restarted.close()
    assert input_paths(harness.root) == [path]


def test_small_chunk_receipts_have_fixed_size_bookkeeping_and_exact_boundaries(harness):
    token = harness.store.begin("clip.wav", MAX_BYTES)["token"]
    for offset in range(64):
        harness.store.append(token, offset, encoded(bytes([offset])))
    assert len(harness.store._uploads[token].boundaries) == MAX_BYTES // 8 + 1
    assert harness.store.append(token, 1, encoded(b"\x01"))["offset"] == 64
    with pytest.raises(ValueError):
        harness.store.append(token, 1, encoded(b"\x01\x02"))


def test_restart_refuses_unmarked_existing_private_root_without_adoption(tmp_path):
    root = tmp_path / "data"
    private = root / "cache" / "reference-uploads"
    private.mkdir(parents=True)
    foreign = private / "foreign.wav"
    foreign.write_bytes(b"foreign")
    with pytest.raises(RuntimeError, match="unmarked"):
        module().ReferenceUploads(root, job_status=lambda job: None)
    assert list(private.iterdir()) == [foreign]
    assert foreign.read_bytes() == b"foreign"

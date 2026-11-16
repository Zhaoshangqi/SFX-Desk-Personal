from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from sfx_model_kit import reference_preparation, reference_preview, reference_upload, request_context


PROJECT = Path(__file__).resolve().parents[1]
FFMPEG = PROJECT / "models" / "tools" / "ffmpeg" / "ffmpeg.exe"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_audio(path, frames=4800):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(48000)
        output.writeframes(b"\x00\x10\x00\xf0" * frames)


def forbidden_decode(*args, **kwargs):
    pytest.fail("This boundary must not reach the decoder or model")


@pytest.fixture
def media(tmp_path, monkeypatch):
    assert tmp_path.is_relative_to(PROJECT / ".cache")
    assert os.name != "nt" or tmp_path.drive.lower() == "e:"
    assert FFMPEG.is_file()
    monkeypatch.setattr(reference_preview, "resolve_ffmpeg", lambda: FFMPEG)
    monkeypatch.setattr(reference_preparation, "ClapRuntime", forbidden_decode)
    monkeypatch.setattr(reference_preparation, "verify_models", forbidden_decode)
    source = tmp_path / "review.wav"
    write_audio(source)
    return SimpleNamespace(source=source, sha=sha256(source), duration=0.1,
                           cache=reference_preview.ReferencePreviewCache(tmp_path / "data"))


def audition(media):
    return media.cache.prepare(media.source, media.sha, media.duration)


def assert_clean_media(media):
    preparation = media.cache.data_root / "cache" / "reference-preparation"
    assert not preparation.exists() or not list(preparation.iterdir())
    assert not list(media.cache.root.glob(".stage-*"))


def assert_unpublished(media, context):
    assert not context.committed
    assert not list(media.cache.root.rglob("audio.wav"))
    assert_clean_media(media)


def test_cache_skips_corrupt_generation_and_reuses_valid_pair_without_source(media, monkeypatch):
    first = audition(media)
    first_metadata = Path(first["path"]).with_name("metadata.json")
    original_metadata = first_metadata.read_bytes()
    first_metadata.write_text("{", encoding="utf-8")
    second = audition(media)
    first_metadata.write_bytes(original_metadata)
    ordered = sorted([first, second], key=lambda result: result["path"])
    corrupt_metadata = Path(ordered[0]["path"]).with_name("metadata.json")
    corrupt_metadata.write_text("{", encoding="utf-8")
    before = {path: path.read_bytes() for path in media.cache.root.rglob("*") if path.is_file()}
    media.source.unlink()
    monkeypatch.setattr(reference_preview, "_copy_source", forbidden_decode)
    monkeypatch.setattr(reference_preview, "run_ffmpeg", forbidden_decode)
    restarted = reference_preview.ReferencePreviewCache(media.cache.data_root)
    context = request_context.RequestContext()
    with request_context.request_context(context):
        assert restarted.prepare(media.source, media.sha, media.duration) == ordered[1]
    assert context.committed
    assert {path: path.read_bytes() for path in before} == before
    assert_clean_media(media)


@pytest.mark.parametrize("duration", [float("nan"), float("inf"), -float("inf"), True, "0.1", 3601],
                         ids=["nan", "positive-inf", "negative-inf", "bool", "string", "too-long"])
def test_cached_audio_does_not_bypass_prepared_duration_validation(media, monkeypatch, duration):
    result = audition(media)
    before = Path(result["path"]).read_bytes()
    monkeypatch.setattr(reference_preview, "run_ffmpeg", forbidden_decode)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(ValueError):
        media.cache.prepare(media.source, media.sha, duration)
    assert not context.committed
    assert Path(result["path"]).read_bytes() == before
    assert_clean_media(media)


@pytest.mark.parametrize("suffix", ["wav", "mp3", "flac", "aif", "aiff", "ogg"])
def test_real_decoder_rejects_malformed_media_without_publication(media, monkeypatch, suffix):
    media.source = media.source.with_suffix("." + suffix)
    media.source.write_bytes(b"This is not an audio stream.\n" * 16)
    media.sha = sha256(media.source)
    original = reference_preview.run_ffmpeg
    commands = []

    def real_decode(command):
        commands.append(command)
        return original(command)

    monkeypatch.setattr(reference_preview, "run_ffmpeg", real_decode)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(subprocess.CalledProcessError):
        audition(media)
    assert len(commands) == 1
    assert sha256(media.source) == media.sha
    assert_unpublished(media, context)


def test_source_over_thirty_mib_rejected_before_copy_or_decode(media, monkeypatch):
    with media.source.open("r+b") as source:
        source.truncate(reference_upload.MAX_SOURCE_BYTES + 1)
    monkeypatch.setattr(reference_preview, "run_ffmpeg", forbidden_decode)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(ValueError, match="30 MiB"):
        audition(media)
    assert media.source.stat().st_size == reference_upload.MAX_SOURCE_BYTES + 1
    assert_unpublished(media, context)


def test_real_copy_cancels_after_written_block_without_decoding(media, monkeypatch):
    write_audio(media.source, frames=48000)
    media.sha = sha256(media.source)
    media.duration = 1.0
    context = request_context.RequestContext()
    original = reference_preparation._check_cancel
    copied_sizes = []

    def cancel_after_written_block(adapter):
        for copied in (media.cache.data_root / "cache" / "reference-preparation").glob("*/source.wav"):
            size = copied.stat().st_size
            if size:
                copied_sizes.append(size)
                context.cancel()
        return original(adapter)

    monkeypatch.setattr(reference_preparation, "_check_cancel", cancel_after_written_block)
    monkeypatch.setattr(reference_preview, "run_ffmpeg", forbidden_decode)
    with request_context.request_context(context), pytest.raises(request_context.RequestCancelled):
        audition(media)
    assert copied_sizes and 0 < copied_sizes[0] < media.source.stat().st_size
    assert sha256(media.source) == media.sha
    assert_unpublished(media, context)


def test_original_changes_during_decode_but_verified_snapshot_remains_playable(media, monkeypatch):
    original = reference_preview.run_ffmpeg
    commands = []

    def change_original(command):
        copied = Path(command[command.index("-i") + 1])
        assert copied != media.source and sha256(copied) == media.sha
        write_audio(media.source, frames=9600)
        commands.append(command)
        return original(command)

    monkeypatch.setattr(reference_preview, "run_ffmpeg", change_original)
    result = audition(media)
    assert result["sourceSha256"] == media.sha
    assert result["frames"] == 4800
    assert sha256(media.source) != media.sha
    assert len(commands) == 1
    media.source.unlink()
    assert audition(media) == result
    assert len(commands) == 1
    assert_clean_media(media)


def test_missing_source_with_corrupt_cache_fails_without_destroying_existing_audio(media, monkeypatch):
    result = audition(media)
    audio = Path(result["path"])
    metadata = audio.with_name("metadata.json")
    content = json.loads(metadata.read_text(encoding="utf-8"))
    content["result"]["peaks"][-1] = float("nan")
    metadata.write_text(json.dumps(content), encoding="utf-8")
    before = audio.read_bytes(), metadata.read_bytes()
    media.source.unlink()
    monkeypatch.setattr(reference_preview, "run_ffmpeg", forbidden_decode)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(FileNotFoundError):
        audition(media)
    assert not context.committed
    assert (audio.read_bytes(), metadata.read_bytes()) == before
    assert_clean_media(media)


def test_foreign_replacement_of_staging_directory_is_preserved(media, monkeypatch):
    original = reference_preview.run_ffmpeg
    saved = media.source.parent / "saved-owned-stage"
    replacements = []

    def replace_stage(command):
        original(command)
        staging = Path(command[-1]).parent
        assert staging.resolve().is_relative_to(media.cache.root)
        assert saved.resolve().is_relative_to(media.source.parent)
        staging.rename(saved)
        staging.mkdir()
        foreign = staging / "keep.wav"
        foreign.write_bytes(b"foreign replacement")
        replacements.append(foreign)

    monkeypatch.setattr(reference_preview, "run_ffmpeg", replace_stage)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(RuntimeError, match="replaced"):
        audition(media)
    assert not context.committed
    assert replacements[0].read_bytes() == b"foreign replacement"
    assert (saved / "audio.wav").is_file()
    assert sha256(media.source) == media.sha
    assert not list(media.cache.root.rglob("metadata.json"))


@pytest.fixture
def uploads(tmp_path):
    assert tmp_path.is_relative_to(PROJECT / ".cache")
    state = SimpleNamespace(jobs={}, calls=[], now=100.0, root=tmp_path / "upload-data")

    def status(job_id):
        return dict(state.jobs[job_id])

    def starter(path, display_name):
        assert Path(path).is_file()
        job = {"id": f"review-job-{len(state.calls)}", "state": "running", "fileName": display_name}
        state.calls.append((path, display_name))
        state.jobs[job["id"]] = dict(job)
        return job

    state.starter = starter
    state.store = reference_upload.ReferenceUploads(state.root, job_status=status, monotonic=lambda: state.now)
    yield state
    for job in state.jobs.values():
        job["state"] = "cancelled"
    state.store.close()


def encoded(content):
    return base64.b64encode(content).decode("ascii")


def sealed(uploads, content=b"owned bytes", name="review.wav"):
    token = uploads.store.begin(name, len(content))["token"]
    for offset in range(0, len(content), reference_upload.CHUNK_BYTES):
        uploads.store.append(token, offset, encoded(content[offset:offset + reference_upload.CHUNK_BYTES]))
    return uploads.store.seal(token)


def concurrent_calls(operation, count=8):
    barrier = threading.Barrier(count)

    def ready():
        barrier.wait(timeout=5)
        return operation()

    with ThreadPoolExecutor(max_workers=count) as executor:
        futures = [executor.submit(ready) for position in range(count)]
        return [future.result(timeout=10) for future in futures]


def test_concurrent_append_seal_start_retries_admit_one_immutable_upload(uploads):
    content = b"concurrent reference"
    token = uploads.store.begin("retry.wav", len(content))["token"]
    receipts = concurrent_calls(lambda: uploads.store.append(token, 0, encoded(content)))
    assert receipts == [{"token": token, "offset": len(content)}] * 8
    descriptors = concurrent_calls(lambda: uploads.store.seal(token))
    assert all(descriptor == descriptors[0] for descriptor in descriptors)
    assert Path(descriptors[0]["path"]).read_bytes() == content
    assert descriptors[0]["sha256"] == hashlib.sha256(content).hexdigest()
    jobs = concurrent_calls(lambda: uploads.store.start(token, uploads.starter))
    assert all(job == jobs[0] for job in jobs)
    assert len(uploads.calls) == 1
    assert uploads.store.release(token) == {"released": True, "pending": True, "jobId": jobs[0]["id"]}


def test_repeated_release_revokes_only_its_token_and_never_retargets_next_job(uploads):
    first = sealed(uploads, name="first.wav")
    second = sealed(uploads, name="second.wav")
    first_job = uploads.store.start(first["token"], uploads.starter)
    second_job = uploads.store.start(second["token"], uploads.starter)
    receipt = uploads.store.release(first["token"])
    assert receipt == {"released": True, "pending": True, "jobId": first_job["id"]}
    for operation in [lambda: uploads.store.release(first["token"]),
                      lambda: uploads.store.start(first["token"], uploads.starter),
                      lambda: uploads.store.seal(first["token"]),
                      lambda: uploads.store.append(first["token"], 0, encoded(b"owned bytes"))]:
        with pytest.raises(KeyError):
            operation()
    assert uploads.store.start(second["token"], uploads.starter) == second_job
    assert Path(first["path"]).is_file() and Path(second["path"]).is_file()
    assert len(uploads.calls) == 2


@pytest.mark.parametrize("terminal", ["completed", "failed", "cancelled"])
def test_lost_start_release_retains_capacity_until_own_job_is_terminal(uploads, terminal):
    first = sealed(uploads, name="lost-start.wav")
    second = sealed(uploads, name="unrelated.wav")
    first_job = uploads.store.start(first["token"], uploads.starter)
    second_job = uploads.store.start(second["token"], uploads.starter)
    remaining = [sealed(uploads, name=f"held-{position}.wav") for position in range(2)]
    receipt = uploads.store.release(first["token"])
    assert receipt == {"released": True, "pending": True, "jobId": first_job["id"]}
    assert receipt["jobId"] != second_job["id"]
    with pytest.raises(RuntimeError, match="capacity"):
        uploads.store.begin("overflow.wav", 1)
    uploads.jobs[first_job["id"]]["cancelRequested"] = True
    with pytest.raises(RuntimeError, match="capacity"):
        uploads.store.begin("still-active.wav", 1)
    assert Path(first["path"]).is_file()
    uploads.jobs[first_job["id"]]["state"] = terminal
    new_token = uploads.store.begin("replacement.wav", 1)["token"]
    assert not Path(first["path"]).exists()
    assert all(Path(descriptor["path"]).is_file() for descriptor in [second, *remaining])
    assert uploads.store.start(second["token"], uploads.starter) == second_job
    assert uploads.store.release(new_token) == {"released": True, "pending": False}
    assert len(uploads.calls) == 2


@pytest.mark.parametrize("operation", ["append", "seal", "start", "release"])
def test_expired_upload_cannot_borrow_new_upload_or_job(uploads, operation):
    expired = sealed(uploads)
    uploads.now += 301
    current = sealed(uploads, name="current.wav")
    current_job = uploads.store.start(current["token"], uploads.starter)
    arguments = {"append": (expired["token"], 0, encoded(b"owned bytes")),
                 "seal": (expired["token"],), "start": (expired["token"], uploads.starter),
                 "release": (expired["token"],)}
    with pytest.raises(KeyError):
        getattr(uploads.store, operation)(*arguments[operation])
    assert not Path(expired["path"]).exists()
    assert Path(current["path"]).read_bytes() == b"owned bytes"
    assert uploads.store.start(current["token"], uploads.starter) == current_job
    assert len(uploads.calls) == 1


@pytest.mark.parametrize("payload", ["YQ==\n", "YR==", "!", "\u4e2d", None, "oversized"],
                         ids=["whitespace", "pad-bits", "malformed", "unicode", "nonstring", "oversized"])
def test_invalid_chunk_after_valid_prefix_does_not_poison_retry_or_seal(uploads, payload):
    token = uploads.store.begin("valid-prefix.wav", 2)["token"]
    uploads.store.append(token, 0, encoded(b"a"))
    if payload == "oversized":
        payload = encoded(b"b" * (reference_upload.CHUNK_BYTES + 1))
    with pytest.raises(ValueError):
        uploads.store.append(token, 1, payload)
    assert uploads.store.append(token, 0, encoded(b"a"))["offset"] == 1
    assert uploads.store.append(token, 1, encoded(b"b"))["offset"] == 2
    descriptor = uploads.store.seal(token)
    assert descriptor["sha256"] == hashlib.sha256(b"ab").hexdigest()
    assert Path(descriptor["path"]).read_bytes() == b"ab"

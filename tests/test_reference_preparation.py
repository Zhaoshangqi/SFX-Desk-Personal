from __future__ import annotations

import hashlib
import importlib
import io
import os
import shutil
import subprocess
import threading
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit.audio import (
    TARGET_SAMPLE_RATE,
    iter_model_windows,
    load_audio_mono,
    resolve_ffmpeg,
)
from sfx_model_kit.runtime import ClapRuntime


AUDIO_MODEL = "onnx/quantized/clap_audio_encoder_f32.onnx"
MODEL_HASH = "a" * 64
TERMINAL = {"completed", "failed", "cancelled"}
REAL_POPEN = subprocess.Popen


def module():
    name = "sfx_model_kit.reference_preparation"
    assert importlib.util.find_spec(name) is not None, "reference preparation module is missing"
    return importlib.import_module(name)


def test_module_exposes_reference_preparation():
    assert callable(module().ReferencePreparation)


def wait_done(service, job, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = service.status(job["id"])
        if result["state"] in TERMINAL:
            return result
        time.sleep(0.005)
    pytest.fail(f"job did not finish: {service.status(job['id'])}")


def synthetic_pcm(seconds):
    samples = np.arange(int(seconds * TARGET_SAMPLE_RATE), dtype=np.float32)
    return np.sin(samples * 0.013) * (0.1 + samples / TARGET_SAMPLE_RATE / 100)


def encoded_window(window):
    embedding = np.zeros((1, 512), dtype=np.float32)
    embedding[0, :4] = [window[0], window[-1], np.abs(window).mean(), 0.1]
    return embedding


class FakeSession:
    def __init__(self):
        self.windows = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.output = None

    def run(self, outputs, inputs):
        assert outputs == ["audio_embedding"]
        assert set(inputs) == {"waveform"}
        waveform = inputs["waveform"]
        assert waveform.shape == (1, 480000)
        assert waveform.dtype == np.float32
        self.windows.append(waveform[0].copy())
        self.entered.set()
        assert self.release.wait(5), "synthetic inference was not released"
        return [self.output if self.output is not None else encoded_window(waveform[0])]


class FakePopen:
    def __init__(self, harness, args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.returncode = None
        self.terminated = False
        self.killed = False
        self.harness = harness
        self.stdout = io.BytesIO(harness.pcm.tobytes() + harness.extra_pcm)
        self.stderr = io.BytesIO(harness.stderr)
        harness.processes.append(self)
        harness.launched.set()

    def poll(self):
        if self.returncode is None and not self.harness.hang:
            self.returncode = self.harness.returncode
        return self.returncode

    def terminate(self):
        self.terminated = True
        if not self.harness.ignore_terminate:
            self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        result = self.poll()
        if result is None:
            raise subprocess.TimeoutExpired(self.args, timeout)
        return result


@pytest.fixture
def cache_root():
    root = Path(__file__).resolve().parents[1] / ".cache" / "reference-preparation-tests"
    if os.name == "nt":
        assert root.drive.lower() == "e:"
    root.mkdir(parents=True, exist_ok=True)
    owned = root / str(uuid.uuid4())
    owned.mkdir()
    try:
        yield owned
    finally:
        assert owned.resolve().parent == root.resolve()
        shutil.rmtree(owned)


@pytest.fixture
def harness(monkeypatch, cache_root):
    preparation = module()
    state = SimpleNamespace(
        pcm=synthetic_pcm(0.25), extra_pcm=b"", stderr=b"", returncode=0,
        hang=False, ignore_terminate=False, processes=[], launched=threading.Event(),
        session=FakeSession(), runtime_calls=[], verification_calls=[],
        source=cache_root / "synthetic.wav", data_root=cache_root / "data",
        model_root=cache_root / "fake-models", root=cache_root,
    )
    state.source.write_bytes(b"synthetic reference source")

    def verify(model_root):
        state.verification_calls.append((model_root, threading.current_thread()))
        return {AUDIO_MODEL: MODEL_HASH}

    def runtime(*args, **kwargs):
        state.runtime_calls.append((args, kwargs, threading.current_thread()))
        return SimpleNamespace(audio_session=state.session)

    monkeypatch.setattr(preparation, "verify_models", verify)
    monkeypatch.setattr(preparation, "ClapRuntime", runtime)
    monkeypatch.setattr(preparation, "resolve_ffmpeg", lambda: cache_root / "fake-ffmpeg.exe")
    monkeypatch.setattr(preparation.subprocess, "Popen", lambda *args, **kwargs: FakePopen(state, *args, **kwargs))
    state.service = preparation.ReferencePreparation(state.data_root, state.model_root)
    try:
        yield state
    finally:
        state.session.release.set()
        state.service.close()


def assert_clean(harness):
    root = harness.data_root / "cache" / "reference-preparation"
    assert not root.exists() or list(root.iterdir()) == []


def test_complete_descriptor_is_exact_and_source_is_unchanged(harness):
    source_bytes = harness.source.read_bytes()
    before = harness.source.stat()
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "completed", result
    reference = result["reference"]
    assert set(reference) == {
        "version", "fileName", "sha256", "modelSha256", "embeddingSpaceId",
        "preprocessing", "durationSeconds", "embedding",
    }
    assert reference["version"] == 1
    assert reference["fileName"] == "synthetic.wav"
    assert reference["sha256"] == hashlib.sha256(source_bytes).hexdigest()
    assert reference["modelSha256"] == MODEL_HASH
    assert reference["embeddingSpaceId"] == "clap-lora-v3"
    assert reference["preprocessing"] == "clap-lora-v3-mean-10s-hop5-ffmpeg-v1"
    assert reference["durationSeconds"] == 0.25
    assert len(reference["embedding"]) == 512
    assert all(type(value) is float for value in reference["embedding"])
    assert np.linalg.norm(reference["embedding"]) == pytest.approx(1, abs=1e-6)
    assert result["phase"] == "completed"
    assert result["completedWindows"] == result["totalWindows"] == 1
    assert harness.source.read_bytes() == source_bytes
    assert harness.source.stat().st_mtime_ns == before.st_mtime_ns
    assert len(harness.verification_calls) == len(harness.runtime_calls) == 1
    assert harness.runtime_calls[0][1]["intra_op_threads"] == 2
    assert harness.runtime_calls[0][2].daemon
    assert harness.verification_calls[0][1] is not threading.current_thread()
    assert_clean(harness)


@pytest.mark.parametrize("seconds", [0.3, 6.25, 10, 10.0001, 15, 21.25])
def test_streaming_windows_and_normalized_mean_match_runtime(harness, seconds):
    harness.pcm = synthetic_pcm(seconds)
    expected_windows = [window for _, _, window in iter_model_windows(harness.pcm, TARGET_SAMPLE_RATE)]
    runtime = object.__new__(ClapRuntime)
    runtime._audio_session = FakeSession()
    expected_embedding = runtime.embed_waveform(harness.pcm, TARGET_SAMPLE_RATE)[0]
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "completed", result
    assert len(harness.session.windows) == len(expected_windows)
    for actual, expected in zip(harness.session.windows, expected_windows):
        np.testing.assert_array_equal(actual, expected)
    np.testing.assert_allclose(result["reference"]["embedding"], expected_embedding, atol=1e-7)
    assert result["totalWindows"] == result["completedWindows"] == len(expected_windows)
    assert_clean(harness)


@pytest.mark.parametrize("path", [
    "", "relative.wav", "E:relative.wav", r"\relative.wav", "https://host/tone.wav",
    "file:///E:/tone.wav", r"\\.\pipe\tone.wav", r"\\?\E:\tone.wav",
    r"\??\E:\tone.wav", r"E:\tone.wav:secret", r"E:\CON.wav",
    r"E:\folder\LPT9.mp3", r"E:\AUX\tone.wav", "E:\\bad\x00.wav",
    r"E:\tone.exe", r"E:\wild*.wav", r"E:\folder.\tone.wav", None, 42,
    r"E:\CON .wav", r"E:\lpt1 .flac", r"E:\NUL  .mp3", r"E:\COM¹ .aif",
])
def test_start_rejects_non_regular_path_syntax_without_io(harness, path):
    with pytest.raises(ValueError):
        harness.service.start(path)
    assert not harness.processes
    assert not harness.runtime_calls


def test_start_never_stats_hashes_decodes_or_initializes_on_caller(harness, monkeypatch):
    main_thread = threading.current_thread()
    original_stat = Path.stat
    original_open = Path.open

    def guard_stat(path, *args, **kwargs):
        assert threading.current_thread() is not main_thread, "synchronous filesystem stat"
        return original_stat(path, *args, **kwargs)

    def guard_open(path, *args, **kwargs):
        assert threading.current_thread() is not main_thread, "synchronous filesystem open"
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as guarded:
        guarded.setattr(Path, "stat", guard_stat)
        guarded.setattr(Path, "open", guard_open)
        job = harness.service.start(str(harness.source))
    assert wait_done(harness.service, job)["state"] == "completed"


def test_single_active_job_and_progress_snapshots(harness):
    harness.pcm = synthetic_pcm(21.25)
    harness.session.release.clear()
    job = harness.service.start(str(harness.source))
    assert harness.session.entered.wait(3)
    snapshot = harness.service.status(job["id"])
    assert snapshot["state"] == "running"
    assert snapshot["phase"] == "embedding"
    assert snapshot["completedWindows"] == 0
    assert snapshot["totalWindows"] == 4
    with pytest.raises(RuntimeError, match="active|busy"):
        harness.service.start(str(harness.source))
    snapshot["totalWindows"] = -100
    assert harness.service.status(job["id"])["totalWindows"] == 4
    harness.session.release.set()
    completed = wait_done(harness.service, job)
    completed["reference"]["embedding"][0] = 100
    assert harness.service.status(job["id"])["reference"]["embedding"][0] != 100


def test_concurrent_starts_only_admit_one_job(harness):
    harness.hang = True
    gate = threading.Barrier(8)

    def start():
        gate.wait()
        try:
            return harness.service.start(str(harness.source))
        except RuntimeError:
            return None

    with ThreadPoolExecutor(max_workers=8) as executor:
        admitted = [job for job in executor.map(lambda _: start(), range(8)) if job]
    assert len(admitted) == 1
    harness.service.cancel(admitted[0]["id"])
    assert wait_done(harness.service, admitted[0])["state"] == "cancelled"
    assert_clean(harness)


def test_cancel_during_inference_discards_result_and_does_not_cache(harness):
    harness.pcm = synthetic_pcm(21.25)
    harness.session.release.clear()
    job = harness.service.start(str(harness.source))
    assert harness.session.entered.wait(3)
    harness.service.cancel(job["id"])
    harness.session.release.set()
    result = wait_done(harness.service, job)
    assert result["state"] == "cancelled"
    assert "reference" not in result
    assert len(harness.session.windows) == 1
    assert_clean(harness)
    assert wait_done(harness.service, harness.service.start(str(harness.source)))["state"] == "completed"
    assert len(harness.session.windows) == 5


@pytest.mark.parametrize("operation", ["cancel", "timeout", "close"])
def test_running_decoder_is_stopped_and_cleaned(harness, monkeypatch, operation):
    harness.hang = True
    harness.ignore_terminate = True
    if operation == "timeout":
        monkeypatch.setattr(module(), "DECODE_TIMEOUT_SECONDS", 0.05)
    job = harness.service.start(str(harness.source))
    assert harness.launched.wait(3)
    if operation == "cancel":
        harness.service.cancel(job["id"])
    elif operation == "close":
        harness.service.close()
    result = wait_done(harness.service, job)
    assert result["state"] == ("failed" if operation == "timeout" else "cancelled")
    if operation == "timeout":
        assert "tim" in result["error"].lower()
    assert harness.processes[0].terminated
    assert harness.processes[0].killed
    assert "reference" not in result
    assert_clean(harness)


def test_repeated_source_uses_full_hash_not_path_size_or_timestamp(harness):
    first = wait_done(harness.service, harness.service.start(str(harness.source)))
    renamed = harness.root / "another.wav"
    renamed.write_bytes(harness.source.read_bytes())
    second = wait_done(harness.service, harness.service.start(str(renamed)))
    assert second["reference"]["fileName"] == "another.wav"
    assert second["reference"]["sha256"] == first["reference"]["sha256"]
    assert len(harness.session.windows) == len(harness.processes) == 1
    before = harness.source.stat()
    harness.source.write_bytes(b"X" * before.st_size)
    os.utime(harness.source, ns=(before.st_atime_ns, before.st_mtime_ns))
    third = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert third["reference"]["sha256"] != first["reference"]["sha256"]
    assert len(harness.session.windows) == len(harness.processes) == 2
    assert len(harness.verification_calls) == len(harness.runtime_calls) == 1
    assert_clean(harness)


def test_completed_history_and_embedding_cache_are_bounded(harness):
    completed = []
    for index in range(18):
        harness.source.write_bytes(f"synthetic source {index}".encode())
        completed.append(wait_done(harness.service, harness.service.start(str(harness.source))))
    for job in completed[:2]:
        with pytest.raises(KeyError):
            harness.service.status(job["id"])
    for job in completed[2:]:
        assert harness.service.status(job["id"])["state"] == "completed"
    harness.source.write_bytes(b"synthetic source 10")
    wait_done(harness.service, harness.service.start(str(harness.source)))
    assert len(harness.session.windows) == 18
    harness.source.write_bytes(b"synthetic source 9")
    wait_done(harness.service, harness.service.start(str(harness.source)))
    assert len(harness.session.windows) == 19


@pytest.mark.parametrize("output", [
    np.full((1, 512), np.nan, dtype=np.float32),
    np.full((1, 512), np.inf, dtype=np.float32),
    np.zeros((1, 512), dtype=np.float32),
    np.ones((1, 511), dtype=np.float32),
    np.ones((2, 512), dtype=np.float32),
])
def test_invalid_model_output_is_rejected_and_not_cached(harness, output):
    harness.session.output = output
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "failed"
    assert "reference" not in result
    assert_clean(harness)
    harness.session.output = None
    assert wait_done(harness.service, harness.service.start(str(harness.source)))["state"] == "completed"
    assert len(harness.processes) == 2


@pytest.mark.parametrize("failure", ["empty", "nan", "inf", "partial", "exit", "stderr", "oversize"])
def test_invalid_decoder_output_is_rejected(harness, monkeypatch, failure):
    if failure == "empty":
        harness.pcm = np.zeros(0, dtype=np.float32)
    elif failure == "nan":
        harness.pcm[-1] = np.nan
    elif failure == "inf":
        harness.pcm[0] = np.inf
    elif failure == "partial":
        harness.extra_pcm = b"x"
    elif failure == "exit":
        harness.returncode = 1
    elif failure == "stderr":
        harness.stderr = b"decoder corruption\n" * 100000
    else:
        monkeypatch.setattr(module(), "MAX_DURATION_SECONDS", 0.1)
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "failed", result
    assert "reference" not in result
    assert not harness.session.windows
    assert_clean(harness)


def test_ffmpeg_receives_only_owned_copy_and_safe_bounded_arguments(harness):
    wait_done(harness.service, harness.service.start(str(harness.source)))
    process = harness.processes[0]
    args = process.args
    assert "-nostdin" in args
    assert args[args.index("-v") + 1] == "error"
    assert args[args.index("-protocol_whitelist") + 1] == "file,pipe"
    assert args[args.index("-t") + 1] == "3600.000020833"
    assert args[args.index("-ar") + 1] == "48000"
    assert args[args.index("-ac") + 1] == "1"
    assert args[-3:] == ["-f", "f32le", "pipe:1"]
    assert str(harness.source) not in args
    copied = Path(args[args.index("-i") + 1])
    assert copied.is_relative_to(harness.data_root / "cache" / "reference-preparation")
    assert process.kwargs["stdin"] == subprocess.DEVNULL
    assert process.kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert not process.kwargs.get("shell", False)


def test_missing_oversize_and_non_regular_source_fail_in_background(harness, monkeypatch):
    for source in [harness.root / "missing.wav", harness.root / "folder.wav"]:
        if source.name == "folder.wav":
            source.mkdir()
        result = wait_done(harness.service, harness.service.start(str(source)))
        assert result["state"] == "failed"
    monkeypatch.setattr(module(), "MAX_SOURCE_BYTES", 3)
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "failed"
    assert not harness.processes
    assert_clean(harness)


def test_insufficient_pcm_disk_space_fails_without_decoder(harness, monkeypatch):
    monkeypatch.setattr(module().shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "failed"
    assert "space" in result["error"].lower()
    assert not harness.processes
    assert_clean(harness)


def test_unknown_job_and_idempotent_close(harness):
    with pytest.raises(KeyError):
        harness.service.status("unknown")
    with pytest.raises(KeyError):
        harness.service.cancel("unknown")
    harness.service.close()
    harness.service.close()
    with pytest.raises(RuntimeError, match="closed"):
        harness.service.start(str(harness.source))


@pytest.mark.parametrize("extension,demuxer", [
    ("wav", "wav"), ("mp3", "mp3"), ("flac", "flac"),
    ("aif", "aiff"), ("aiff", "aiff"), ("ogg", "ogg"),
])
def test_decoder_cannot_autodetect_a_local_playlist_disguised_as_audio(harness, extension, demuxer):
    source = harness.root / f"synthetic.{extension}"
    source.write_bytes(b"synthetic payload")
    assert wait_done(harness.service, harness.service.start(str(source)))["state"] == "completed"
    args = harness.processes[0].args
    input_args = args[:args.index("-i")]
    assert "-f" in input_args
    assert input_args[input_args.index("-f") + 1] == demuxer


def test_same_size_timestamp_mutation_during_copy_is_rejected(harness, monkeypatch):
    original_fdopen = module().os.fdopen
    source_info = harness.source.stat()
    mutated = []

    class MutatingReader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, count):
            block = self.stream.read(count)
            if block and not mutated:
                mutated.append(True)
                harness.source.write_bytes(b"Z" * source_info.st_size)
                os.utime(harness.source, ns=(source_info.st_atime_ns, source_info.st_mtime_ns))
            return block

    monkeypatch.setattr(module().os, "fdopen", lambda *args, **kwargs: MutatingReader(original_fdopen(*args, **kwargs)))
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert mutated
    assert result["state"] == "failed", result
    assert "chang" in result["error"].lower()
    assert not harness.processes
    assert_clean(harness)


def test_cancel_interrupts_copy_before_hashing_or_decoding(harness, monkeypatch):
    original_fdopen = module().os.fdopen
    entered = threading.Event()
    release = threading.Event()

    class BlockedReader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, count):
            entered.set()
            assert release.wait(5)
            return self.stream.read(count)

    monkeypatch.setattr(module().os, "fdopen", lambda *args, **kwargs: BlockedReader(original_fdopen(*args, **kwargs)))
    job = harness.service.start(str(harness.source))
    try:
        assert entered.wait(3)
        before = time.monotonic()
        harness.service.cancel(job["id"])
        assert time.monotonic() - before < 0.5
        with pytest.raises(RuntimeError):
            harness.service.start(str(harness.source))
    finally:
        release.set()
    assert wait_done(harness.service, job)["state"] == "cancelled"
    assert not harness.verification_calls
    assert not harness.processes
    assert_clean(harness)


def test_pcm_and_stderr_are_hard_bounded_before_cleanup(harness, monkeypatch):
    preparation = module()
    monkeypatch.setattr(preparation, "MAX_DURATION_SECONDS", 0.1)
    harness.stderr = b"synthetic decoder errors\n" * 200000
    seen = {}
    original_cleanup = preparation._OwnedDirectory.cleanup

    def observe_cleanup(owned):
        seen.update({path.suffix: path.stat().st_size for path in owned.files})
        original_cleanup(owned)

    monkeypatch.setattr(preparation._OwnedDirectory, "cleanup", observe_cleanup)
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "failed"
    assert 0 < seen[".f32le"] <= (4800 + 1) * 4
    assert 0 < seen[".stderr"] <= 65536
    assert_clean(harness)


@pytest.mark.parametrize("excess", [0, 1])
def test_duration_boundary_accepts_exact_limit_but_rejects_one_extra_sample(harness, monkeypatch, excess):
    monkeypatch.setattr(module(), "MAX_DURATION_SECONDS", 0.1)
    harness.pcm = np.ones(4800 + excess, dtype=np.float32) * 0.1
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == ("failed" if excess else "completed"), result
    assert_clean(harness)


@pytest.mark.parametrize("hashes", [{}, {AUDIO_MODEL: "bad"}, {AUDIO_MODEL: "b" * 64}])
def test_descriptor_uses_verified_audio_hash_not_a_manifest_or_text_hash(harness, monkeypatch, hashes):
    monkeypatch.setattr(module(), "verify_models", lambda _: hashes)
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    if hashes.get(AUDIO_MODEL) == "b" * 64:
        assert result["reference"]["modelSha256"] == "b" * 64
    else:
        assert result["state"] == "failed"
        assert not harness.runtime_calls
    assert_clean(harness)


def test_cleanup_preserves_unrelated_cache_entries_and_original_source(harness):
    root = harness.data_root / "cache" / "reference-preparation"
    unrelated = root / "not-owned"
    unrelated.mkdir(parents=True)
    sentinel = unrelated / "keep.wav"
    sentinel.write_bytes(b"unrelated synthetic data")
    result = wait_done(harness.service, harness.service.start(str(harness.source)))
    assert result["state"] == "completed"
    assert sentinel.read_bytes() == b"unrelated synthetic data"
    assert harness.source.is_file()
    assert list(root.iterdir()) == [unrelated]


def test_real_ffmpeg_decodes_only_synthetic_tone_with_fake_model(harness, monkeypatch):
    ffmpeg = resolve_ffmpeg()
    if ffmpeg is None:
        pytest.skip("FFmpeg is not already available")
    monkeypatch.setattr(module(), "resolve_ffmpeg", lambda: ffmpeg)
    monkeypatch.setattr(module().subprocess, "Popen", REAL_POPEN)
    samples = (synthetic_pcm(0.25) * 32767).astype("<i2")
    with wave.open(str(harness.source), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(TARGET_SAMPLE_RATE)
        output.writeframes(samples.tobytes())
    result = wait_done(harness.service, harness.service.start(str(harness.source)), timeout=10)
    assert result["state"] == "completed", result
    assert result["reference"]["durationSeconds"] == 0.25
    expected = list(iter_model_windows(samples.astype(np.float32) / 32768, TARGET_SAMPLE_RATE))[0][2]
    np.testing.assert_array_equal(harness.session.windows[0], expected)
    assert_clean(harness)


def test_decoder_exit_race_does_not_mask_timeout(harness, monkeypatch):
    harness.hang = True
    monkeypatch.setattr(module(), "DECODE_TIMEOUT_SECONDS", 0.05)
    job = harness.service.start(str(harness.source))
    assert harness.launched.wait(3)
    process = harness.processes[0]

    def already_exited():
        process.returncode = -15
        raise ProcessLookupError("synthetic helper already exited")

    process.terminate = already_exited
    result = wait_done(harness.service, job)
    assert result["state"] == "failed"
    assert "timed out" in result["error"]
    assert_clean(harness)


def test_failed_states_also_obey_history_cap(harness):
    jobs = []
    for index in range(18):
        jobs.append(wait_done(harness.service, harness.service.start(str(harness.root / f"missing{index}.wav"))))
    assert all(job["state"] == "failed" for job in jobs)
    with pytest.raises(KeyError):
        harness.service.status(jobs[1]["id"])
    assert harness.service.status(jobs[2]["id"])["state"] == "failed"
    assert_clean(harness)


def test_cancel_before_worker_runs_never_touches_filesystem(harness, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original_run = harness.service._run

    def delayed_run(*args):
        entered.set()
        assert release.wait(5)
        original_run(*args)

    monkeypatch.setattr(harness.service, "_run", delayed_run)
    job = harness.service.start(str(harness.source))
    try:
        assert entered.wait(3)
        assert job["state"] == "queued"
        harness.service.cancel(job["id"])
    finally:
        release.set()
    assert wait_done(harness.service, job)["state"] == "cancelled"
    assert not harness.data_root.exists()
    assert not harness.runtime_calls


def test_real_ffmpeg_rejects_disguised_playlist_and_corrupt_wav(harness, monkeypatch):
    ffmpeg = resolve_ffmpeg()
    if ffmpeg is None:
        pytest.skip("FFmpeg is not already available")
    monkeypatch.setattr(module(), "resolve_ffmpeg", lambda: ffmpeg)
    monkeypatch.setattr(module().subprocess, "Popen", REAL_POPEN)
    harness.source.write_bytes(b"ffconcat version 1.0\nfile 'missing-synthetic.wav'\n")
    result = wait_done(harness.service, harness.service.start(str(harness.source)), timeout=10)
    assert result["state"] == "failed"
    assert "FFmpeg decoder error" in result["error"]
    assert not harness.session.windows
    assert_clean(harness)


@pytest.mark.parametrize("sample_rate,channels", [(32000, 2), (48000, 6)])
def test_ffmpeg_preprocessing_is_distinct_from_indexer_decode(harness, monkeypatch, sample_rate, channels):
    ffmpeg = resolve_ffmpeg()
    if ffmpeg is None:
        pytest.skip("FFmpeg is not already available")
    monkeypatch.setattr(module(), "resolve_ffmpeg", lambda: ffmpeg)
    monkeypatch.setattr(module().subprocess, "Popen", REAL_POPEN)
    timeline = np.arange(sample_rate // 4, dtype=np.float32) / sample_rate
    audio = np.stack([
        np.sin(2 * np.pi * (440 + channel * 137) * timeline) * (0.1 + channel * 0.01)
        for channel in range(channels)
    ], axis=1)
    with wave.open(str(harness.source), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes((audio * 32767).astype("<i2").tobytes())
    indexer_pcm, indexer_rate = load_audio_mono(harness.source)
    indexer_window = list(iter_model_windows(indexer_pcm, indexer_rate))[0][2]
    result = wait_done(harness.service, harness.service.start(str(harness.source)), timeout=10)
    assert result["state"] == "completed", result
    assert result["reference"]["preprocessing"] == "clap-lora-v3-mean-10s-hop5-ffmpeg-v1"
    assert not np.allclose(harness.session.windows[0], indexer_window, atol=1e-7)
    assert_clean(harness)

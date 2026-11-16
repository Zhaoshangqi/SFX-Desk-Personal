from __future__ import annotations

import hashlib
import importlib
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import preview_cancellation, reference_preparation, request_context
from test_preview_cancellation import owned_decoder


PROJECT = Path(__file__).resolve().parents[1]
FFMPEG = PROJECT / "models" / "tools" / "ffmpeg" / "ffmpeg.exe"


def module():
    name = "sfx_model_kit.reference_preview"
    assert importlib.util.find_spec(name) is not None, "reference audition module is missing"
    return importlib.import_module(name)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def harness(tmp_path, monkeypatch):
    assert tmp_path.is_relative_to(PROJECT / ".cache")
    assert os.name != "nt" or tmp_path.drive.lower() == "e:"
    assert FFMPEG.is_file()
    audition = module()
    monkeypatch.setattr(audition, "resolve_ffmpeg", lambda: FFMPEG)

    def forbidden_model(*args, **kwargs):
        pytest.fail("Audition must not load or rerun CLAP")

    monkeypatch.setattr(reference_preparation, "ClapRuntime", forbidden_model)
    monkeypatch.setattr(reference_preparation, "verify_models", forbidden_model)
    samples = np.column_stack((np.arange(4800, dtype=np.int16) - 2400,
                               1200 - np.arange(4800, dtype=np.int16)))
    source = tmp_path / "source.wav"
    sf.write(source, samples, 48000, subtype="PCM_16")
    cache = audition.ReferencePreviewCache(tmp_path / "data")
    return SimpleNamespace(module=audition, source=source, sha=digest(source), samples=samples,
                           duration=.1, cache=cache, root=tmp_path / "data")


def prepare(harness):
    return harness.cache.prepare(str(harness.source), harness.sha, harness.duration)


def published(harness):
    return sorted((harness.root / "cache" / "previews").rglob("audio.wav"))


def assert_no_staging(harness):
    preparation = harness.root / "cache" / "reference-preparation"
    assert not preparation.exists() or list(preparation.iterdir()) == []
    assert not list((harness.root / "cache" / "previews").rglob(".stage-*"))


def manifest(result):
    return Path(result["path"]).with_name("metadata.json")


def test_module_exposes_frozen_constructor():
    assert callable(module().ReferencePreviewCache)


def test_private_lookup_path_tuple_is_accepted(harness):
    result = harness.cache.prepare(harness.source, harness.sha, harness.duration)
    assert result["sourceSha256"] == harness.sha


def test_real_stereo_samples_duration_policy_and_source_unchanged(harness, capsys):
    result = prepare(harness)
    assert set(result) == {"version", "path", "durationSeconds", "sampleRate", "channels",
                           "frames", "peaks", "sourceSha256", "previewPolicy"}
    assert result["version"] == 1
    assert result["sampleRate"] == 48000 and result["channels"] == 2
    assert result["frames"] == 4800 and result["durationSeconds"] == .1
    assert result["sourceSha256"] == harness.sha
    assert "stereo" in result["previewPolicy"] and "pcm16" in result["previewPolicy"]
    assert "clap" not in result["previewPolicy"].lower()
    audio, rate = sf.read(result["path"], dtype="int16", always_2d=True)
    np.testing.assert_array_equal(audio, harness.samples)
    assert rate == 48000 and sf.info(result["path"]).subtype == "PCM_16"
    expected = [float(np.abs(block.astype(np.int32)).max()) / 32768
                for block in np.array_split(harness.samples, 600)]
    assert result["peaks"] == expected
    assert Path(result["path"]).is_relative_to(harness.root / "cache" / "previews")
    assert digest(harness.source) == harness.sha
    assert json.loads(manifest(result).read_text())["result"] == result
    assert_no_staging(harness)
    with capsys.disabled():
        print(f"REAL_FFMPEG stereo PCM16: shape={audio.shape}, rate={rate}, "
              f"duration={result['durationSeconds']}, exact_samples=True, peaks={len(result['peaks'])}")


@pytest.mark.parametrize("suffix,format_name,rate,channels,frames", [
    (".wav", "WAV", 44100, 1, 4409), (".flac", "FLAC", 96000, 2, 9600),
    (".aif", "AIFF", 48000, 1, 17), (".aiff", "AIFF", 48000, 2, 1),
])
def test_real_formats_resampling_and_full_tail(harness, suffix, format_name, rate, channels, frames, capsys):
    source = harness.source.with_suffix(suffix)
    sf.write(source, np.ones((frames, channels)) * .125, rate, format=format_name, subtype="PCM_16")
    expected_frames = int(np.ceil(frames * 48000 / rate))
    result = harness.cache.prepare(str(source), digest(source), expected_frames / 48000)
    decoded, decoded_rate = sf.read(result["path"], always_2d=True)
    assert decoded.shape == (expected_frames, 2)
    assert decoded_rate == 48000 and 1 <= len(result["peaks"]) <= 600
    amplitude = .125 / np.sqrt(2) if channels == 1 else .125
    np.testing.assert_allclose(decoded[-1], [amplitude, amplitude], atol=1 / 32768)
    with capsys.disabled():
        print(f"REAL_FFMPEG {suffix}: input={frames}@{rate}/{channels}ch, "
              f"output={result['frames']}@48000/2ch, duration={result['durationSeconds']}")


@pytest.mark.parametrize("suffix,codec", [(".mp3", "libmp3lame"), (".ogg", "libvorbis")])
def test_real_lossy_formats_strip_metadata(harness, suffix, codec):
    source = harness.source.with_suffix(suffix)
    preview_cancellation.run_ffmpeg([str(FFMPEG), "-v", "error", "-nostdin", "-n",
        "-i", str(harness.source), "-metadata", "title=PRIVATE_REFERENCE_TITLE",
        "-c:a", codec, str(source)])
    owned = reference_preparation._OwnedDirectory(harness.root)
    try:
        pcm = reference_preparation._decode(source, owned, threading.Event())
        duration = pcm.stat().st_size / 4 / 48000
    finally:
        owned.cleanup()
    result = harness.cache.prepare(str(source), digest(source), duration)
    assert abs(result["frames"] - duration * 48000) <= 1
    assert b"PRIVATE_REFERENCE_TITLE" not in Path(result["path"]).read_bytes()
    assert b"LIST" not in Path(result["path"]).read_bytes()[:128]


@pytest.mark.parametrize("sha,duration", [("bad", .1), ("A" * 64, .1), (None, .1),
    ("a" * 64, True), ("a" * 64, "0.1"), ("a" * 64, float("nan")),
    ("a" * 64, float("inf")), ("a" * 64, 0), ("a" * 64, -1), ("a" * 64, 3600.1)])
def test_rejects_invalid_prepared_identity(harness, sha, duration):
    with pytest.raises(ValueError):
        harness.cache.prepare(str(harness.source), sha, duration)
    assert published(harness) == []


@pytest.mark.parametrize("value", ["relative.wav", "https://example.com/audio.wav", "E:/bad.exe"])
def test_rejects_invalid_source_path(harness, value):
    with pytest.raises(ValueError):
        harness.cache.prepare(value, harness.sha, harness.duration)


@pytest.mark.parametrize("change", ["missing", "changed"])
def test_verified_cache_survives_source_loss_or_change_and_restart(harness, monkeypatch, change):
    expected = prepare(harness)
    if change == "missing":
        harness.source.unlink()
    else:
        harness.source.write_bytes(b"different source")
    monkeypatch.setattr(harness.module, "_copy_source", lambda *args: pytest.fail("hit copied source"))
    monkeypatch.setattr(harness.module, "run_ffmpeg", lambda *args: pytest.fail("hit decoded source"))
    cache = harness.module.ReferencePreviewCache(harness.root)
    context = request_context.RequestContext()
    with request_context.request_context(context):
        assert cache.prepare(str(harness.source), harness.sha, harness.duration) == expected
        assert context.committed


@pytest.mark.parametrize("change", ["missing", "changed"])
def test_cache_miss_rejects_source_loss_or_sha_mismatch_before_decode(harness, monkeypatch, change):
    if change == "missing":
        harness.source.unlink()
    else:
        harness.source.write_bytes(b"different bytes")
    monkeypatch.setattr(harness.module, "run_ffmpeg", lambda *args: pytest.fail("unverified decode"))
    with pytest.raises((ValueError, FileNotFoundError)):
        prepare(harness)
    assert_no_staging(harness)
    assert published(harness) == []


def test_mismatch_detected_even_with_original_size_and_mtime(harness, monkeypatch):
    before = harness.source.stat()
    content = bytearray(harness.source.read_bytes())
    content[-1] ^= 1
    harness.source.write_bytes(content)
    os.utime(harness.source, ns=(before.st_atime_ns, before.st_mtime_ns))
    monkeypatch.setattr(harness.module, "run_ffmpeg", lambda *args: pytest.fail("unverified decode"))
    with pytest.raises(ValueError, match="(?i)sha|hash|changed"):
        prepare(harness)


def test_safe_copy_checkpoint_adapter_propagates_request_cancel(harness, monkeypatch):
    context = request_context.RequestContext()

    def cancel_copy(source, owned, adapter):
        with owned.open("partial.wav") as stream:
            stream.write(b"partial")
        context.cancel()
        adapter.is_set()
        pytest.fail("checkpoint adapter swallowed cancellation")

    monkeypatch.setattr(harness.module, "_copy_source", cancel_copy)
    with request_context.request_context(context), pytest.raises(request_context.RequestCancelled):
        prepare(harness)
    assert_no_staging(harness)
    assert not context.committed and published(harness) == []


def test_decode_command_uses_only_verified_copy_and_bounded_policy(harness, monkeypatch):
    original = harness.module.run_ffmpeg
    commands = []

    def inspect(command):
        commands.append(command)
        copied = Path(command[command.index("-i") + 1])
        assert copied != harness.source and digest(copied) == harness.sha
        assert copied.is_relative_to(harness.root / "cache" / "reference-preparation")
        assert command[command.index("-protocol_whitelist") + 1] == "file,pipe"
        assert command[command.index("-f") + 1] == "wav"
        assert command[command.index("-map") + 1] == "0:a:0"
        assert command[command.index("-map_metadata") + 1] == "-1"
        assert command[command.index("-ac") + 1] == "2"
        assert command[command.index("-ar") + 1] == "48000"
        assert command[command.index("-c:a") + 1] == "pcm_s16le"
        assert abs(float(command[command.index("-t") + 1]) - (3600 + 1 / 48000)) < 1e-9
        assert int(command[command.index("-fs") + 1]) <= 172800001 * 4 + 4096
        original(command)

    monkeypatch.setattr(harness.module, "run_ffmpeg", inspect)
    prepare(harness)
    assert len(commands) == 1


@pytest.mark.parametrize("duration,accepted", [(.1 + 1 / 48000, True), (.1 - 1 / 48000, True),
                                            (.1 + 2 / 48000, False), (.1 - 2 / 48000, False)])
def test_prepared_duration_tolerance_is_one_frame(harness, duration, accepted):
    harness.duration = duration
    if accepted:
        assert prepare(harness)["frames"] == 4800
    else:
        with pytest.raises(ValueError, match="(?i)duration|frames"):
            prepare(harness)
        assert published(harness) == []
    assert_no_staging(harness)


@pytest.mark.parametrize("corruption", ["json", "sourceSha256", "frames", "sampleRate", "channels",
    "durationSeconds", "peaks", "path", "previewPolicy", "bytes", "truncated", "samples"])
def test_corrupt_cache_is_not_returned_or_deleted_when_source_missing(harness, corruption):
    result = prepare(harness)
    audio = Path(result["path"])
    metadata = manifest(result)
    content = json.loads(metadata.read_text())
    replacements = {"sourceSha256": "b" * 64, "frames": 1, "sampleRate": 24000,
        "channels": 1, "durationSeconds": .05, "peaks": [.99] * 600,
        "path": str(harness.source), "previewPolicy": "wrong"}
    if corruption in replacements:
        content["result"][corruption] = replacements[corruption]
        metadata.write_text(json.dumps(content))
    elif corruption == "json":
        metadata.write_text("{")
    elif corruption == "bytes":
        content["bytes"] = 1
        metadata.write_text(json.dumps(content))
    elif corruption == "truncated":
        audio.write_bytes(audio.read_bytes()[:-4])
    else:
        data = bytearray(audio.read_bytes())
        data[-1] ^= 1
        audio.write_bytes(data)
    before = {path: path.read_bytes() for path in (audio, metadata)}
    harness.source.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        prepare(harness)
    assert {path: path.read_bytes() for path in before} == before


def test_corrupt_metadata_rebuild_publishes_new_pair_without_replacing_playable_audio(harness):
    original = prepare(harness)
    original_audio = Path(original["path"]).read_bytes()
    manifest(original).write_text("corrupt metadata")
    replacement = prepare(harness)
    assert replacement["path"] != original["path"]
    assert Path(original["path"]).read_bytes() == original_audio
    assert manifest(original).read_text() == "corrupt metadata"
    assert len(published(harness)) == 2


def test_cancelled_entry_does_not_copy_or_decode(harness, monkeypatch):
    context = request_context.RequestContext()
    context.cancel()
    monkeypatch.setattr(harness.module, "_copy_source", lambda *args: pytest.fail("cancelled copy"))
    with request_context.request_context(context), pytest.raises(request_context.RequestCancelled):
        prepare(harness)
    assert published(harness) == []


@pytest.mark.parametrize("failure", ["cancel", "error"])
def test_decode_failure_cleans_own_staging_preserves_previous_pair(harness, monkeypatch, failure):
    old = prepare(harness)
    old_bytes = Path(old["path"]).read_bytes()
    harness.duration = .2
    sf.write(harness.source, np.zeros((9600, 2)), 48000, subtype="PCM_16")
    harness.sha = digest(harness.source)
    context = request_context.RequestContext()

    def fail(command):
        Path(command[-1]).write_bytes(b"partial")
        if failure == "cancel":
            context.cancel()
            request_context.checkpoint()
        raise RuntimeError("decoder failure")

    monkeypatch.setattr(harness.module, "run_ffmpeg", fail)
    with request_context.request_context(context), pytest.raises(RuntimeError):
        prepare(harness)
    assert Path(old["path"]).read_bytes() == old_bytes
    assert not context.committed
    assert_no_staging(harness)


@pytest.mark.parametrize("moment", ["before", "after", "error"])
def test_atomic_pair_publication_precedes_commit(harness, monkeypatch, moment):
    original = Path.rename
    context = request_context.RequestContext()
    observations = []

    def publishing(path, target):
        if path.name.startswith(".stage-"):
            assert not context.committed
            assert {child.name for child in path.iterdir()} == {"audio.wav", "metadata.json"}
            assert not Path(target).exists()
            observations.append(target)
            if moment == "before":
                context.cancel()
                request_context.checkpoint()
            if moment == "error":
                raise OSError("publication failure")
            result = original(path, target)
            assert sf.info(Path(target) / "audio.wav").frames == 4800
            assert (Path(target) / "metadata.json").is_file()
            context.cancel()
            return result
        return original(path, target)

    monkeypatch.setattr(Path, "rename", publishing)
    with request_context.request_context(context), pytest.raises((request_context.RequestCancelled, OSError)):
        prepare(harness)
    assert len(observations) == 1 and not context.committed
    assert len(published(harness)) == (1 if moment == "after" else 0)
    assert_no_staging(harness)
    if moment == "after":
        assert prepare(harness)["frames"] == 4800


def test_success_commit_observes_complete_published_pair(harness, monkeypatch):
    original = harness.module.commit
    observed = []

    def commit():
        paths = published(harness)
        assert len(paths) == 1
        assert sf.info(paths[0]).frames == 4800
        assert paths[0].with_name("metadata.json").is_file()
        observed.append(True)
        original()

    monkeypatch.setattr(harness.module, "commit", commit)
    context = request_context.RequestContext()
    with request_context.request_context(context):
        prepare(harness)
    assert observed == [True] and context.committed


def test_private_root_replacement_refused_without_cleanup_of_foreign_files(harness):
    result = prepare(harness)
    root = Path(result["path"]).parent.parent
    root.rename(root.with_name("saved-root"))
    root.mkdir()
    foreign = root / "keep.wav"
    foreign.write_bytes(b"foreign")
    with pytest.raises((ValueError, RuntimeError), match="(?i)replaced|identity|owned"):
        prepare(harness)
    assert foreign.read_bytes() == b"foreign"


@pytest.mark.parametrize("location", ["audio", "metadata"])
def test_hardlinked_cache_files_rejected_and_not_removed(harness, location):
    result = prepare(harness)
    path = Path(result["path"]) if location == "audio" else manifest(result)
    alias = harness.source.parent / "alias"
    os.link(path, alias)
    harness.source.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        prepare(harness)
    assert path.is_file() and alias.is_file()


def test_foreign_staging_replacement_is_not_deleted(harness, monkeypatch):
    foreign = []

    def replace_output(command):
        output = Path(command[-1])
        output.rename(output.with_name("saved-output"))
        output.write_bytes(b"foreign replacement")
        foreign.append(output)
        raise RuntimeError("failed after replacement")

    monkeypatch.setattr(harness.module, "run_ffmpeg", replace_output)
    with pytest.raises(RuntimeError):
        prepare(harness)
    assert foreign[0].read_bytes() == b"foreign replacement"


def test_decoder_and_conversion_policy_are_cache_identity(harness, monkeypatch):
    first = prepare(harness)
    original = harness.module._decoder_identity
    monkeypatch.setattr(harness.module, "_decoder_identity", lambda path: original(path) + "-changed")
    second = prepare(harness)
    assert second["path"] != first["path"]
    monkeypatch.setattr(harness.module, "PREVIEW_POLICY", harness.module.PREVIEW_POLICY + "-changed")
    third = prepare(harness)
    assert third["path"] not in {first["path"], second["path"]}
    assert all(Path(result["path"]).is_file() for result in (first, second, third))


@pytest.mark.parametrize("failure", ["mutate_audio", "mutate_metadata"])
def test_artifacts_revalidated_after_metadata_write_before_publication(harness, monkeypatch, failure):
    original = harness.module.os.fsync
    changed = []

    def corrupt_after_sync(descriptor):
        original(descriptor)
        candidates = list((harness.root / "cache" / "previews").rglob("metadata.json"))
        if candidates and not changed:
            metadata = candidates[0]
            target = metadata.with_name("audio.wav") if failure == "mutate_audio" else metadata
            with target.open("r+b") as stream:
                stream.seek(-1, os.SEEK_END)
                stream.write(b"!")
            changed.append(target)

    monkeypatch.setattr(harness.module.os, "fsync", corrupt_after_sync)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises((ValueError, RuntimeError)):
        prepare(harness)
    assert changed and not context.committed
    assert published(harness) == []
    assert_no_staging(harness)


@pytest.mark.parametrize("mode", ["sleep", "stderr"])
def test_hidden_decoder_cancellation_reaps_child_and_cleans_output(harness, owned_decoder, mode):
    ready, children, commands = owned_decoder(mode)
    context = request_context.RequestContext()
    context.start()

    def running():
        with request_context.request_context(context):
            return prepare(harness)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(running)
        try:
            deadline = time.monotonic() + 5
            while not ready.is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            assert ready.is_file()
            assert context.cancel() == "requested"
            with pytest.raises(request_context.RequestCancelled):
                future.result(timeout=3)
        finally:
            context.cancel()
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stderr.closed and not context.committed
    assert published(harness) == []
    assert_no_staging(harness)


def test_hidden_decoder_timeout_is_bounded_and_reaped(harness, owned_decoder, monkeypatch):
    ready, children, commands = owned_decoder()
    monkeypatch.setattr(preview_cancellation, "DECODE_TIMEOUT_SECONDS", .2)
    with pytest.raises(subprocess.TimeoutExpired):
        prepare(harness)
    assert len(children) == 1 and children[0].poll() is not None and children[0].stderr.closed
    assert_no_staging(harness)


def test_failed_noisy_decoder_retains_bounded_stderr(harness, owned_decoder):
    ready, children, commands = owned_decoder("failure")
    with pytest.raises(subprocess.CalledProcessError) as error:
        prepare(harness)
    assert error.value.returncode == 7
    assert len(error.value.stderr) == 65536
    assert error.value.stderr.endswith(b"final-error-marker")
    assert children[0].poll() == 7 and children[0].stderr.closed
    assert_no_staging(harness)


def test_waiting_request_cancellation_leaves_lock_owner_alone(harness):
    context = request_context.RequestContext()
    entered = threading.Event()

    def waiting():
        with request_context.request_context(context):
            entered.set()
            prepare(harness)

    harness.cache._lock.acquire()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(waiting)
            assert entered.wait(2)
            context.cancel()
            with pytest.raises(request_context.RequestCancelled):
                future.result(timeout=2)
            assert harness.cache._lock.locked()
    finally:
        harness.cache._lock.release()


def test_cancel_during_peak_validation_preserves_cached_audio(harness, monkeypatch):
    result = prepare(harness)
    before = Path(result["path"]).read_bytes()
    context = request_context.RequestContext()
    original = harness.module.np.abs

    def cancelled_peaks(samples):
        context.cancel()
        return original(samples)

    monkeypatch.setattr(harness.module.np, "abs", cancelled_peaks)
    with request_context.request_context(context), pytest.raises(request_context.RequestCancelled):
        prepare(harness)
    assert Path(result["path"]).read_bytes() == before
    assert not context.committed


@pytest.mark.parametrize("extra_frames", [0, 1])
def test_full_duration_limit_rejects_sentinel_not_truncates(harness, monkeypatch, extra_frames):
    monkeypatch.setattr(harness.module, "MAX_FRAMES", 4800)
    sf.write(harness.source, np.zeros((4800 + extra_frames, 2)), 48000, subtype="PCM_16")
    harness.sha = digest(harness.source)
    if extra_frames:
        with pytest.raises(ValueError, match="(?i)frames"):
            prepare(harness)
        assert published(harness) == []
    else:
        assert prepare(harness)["frames"] == 4800
    assert_no_staging(harness)


@pytest.mark.parametrize("format_name,subtype,channels,rate,frames", [
    ("WAV", "FLOAT", 2, 48000, 4800), ("WAV", "PCM_16", 1, 48000, 4800),
    ("WAV", "PCM_16", 2, 24000, 4800), ("WAV", "PCM_16", 2, 48000, 0),
    ("FLAC", "PCM_16", 2, 48000, 4800),
])
def test_wrong_decoder_output_format_rejected(harness, monkeypatch, format_name, subtype, channels, rate, frames):
    def bad_decode(command):
        sf.write(command[-1], np.zeros((frames, channels)), rate, format=format_name, subtype=subtype)

    monkeypatch.setattr(harness.module, "run_ffmpeg", bad_decode)
    with pytest.raises(ValueError):
        prepare(harness)
    assert published(harness) == []
    assert_no_staging(harness)


def test_source_changed_during_safe_copy_is_rejected(harness, monkeypatch):
    original = reference_preparation._check_cancel
    calls = []

    def change_source(adapter):
        original(adapter)
        calls.append(True)
        if len(calls) == 3:
            harness.source.write_bytes(b"changed during safe copy")

    monkeypatch.setattr(reference_preparation, "_check_cancel", change_source)
    with pytest.raises(ValueError, match="(?i)changed"):
        prepare(harness)
    assert published(harness) == []
    assert_no_staging(harness)


def test_metadata_write_error_cleans_staging_without_commit(harness, monkeypatch):
    original = harness.module._Staging.open

    def failed_open(staging, name):
        if name == "metadata.json":
            raise OSError("metadata write failed")
        return original(staging, name)

    monkeypatch.setattr(harness.module._Staging, "open", failed_open)
    context = request_context.RequestContext()
    with request_context.request_context(context), pytest.raises(OSError, match="metadata write"):
        prepare(harness)
    assert not context.committed and published(harness) == []
    assert_no_staging(harness)


def test_decoder_executable_and_shared_library_bytes_bind_identity(harness):
    decoder = harness.source.parent / "decoder.exe"
    library = decoder.with_name("decoder.dll")
    decoder.write_bytes(b"first decoder")
    library.write_bytes(b"first library")
    initial = harness.module._decoder_identity(decoder)
    decoder.write_bytes(b"other decoder")
    changed_exe = harness.module._decoder_identity(decoder)
    assert changed_exe != initial
    library.write_bytes(b"other library")
    assert harness.module._decoder_identity(decoder) not in {initial, changed_exe}


def test_private_root_reparse_attribute_refused(harness, monkeypatch):
    original = Path.lstat
    root = harness.cache.root

    def reparse(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        if path == root:
            return SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev, st_ino=info.st_ino,
                                   st_file_attributes=0x400)
        return info

    monkeypatch.setattr(Path, "lstat", reparse)
    with pytest.raises(ValueError, match="(?i)replaced|owned"):
        prepare(harness)


def test_unauthorized_data_roots_rejected_without_creation(harness):
    for root in [Path("relative"), *([Path(r"\\server\share\reference-cache")] if os.name == "nt" else [])]:
        with pytest.raises(ValueError):
            harness.module.ReferencePreviewCache(root)


def test_deeply_nested_corrupt_metadata_is_a_cache_miss_not_parser_failure(harness):
    result = prepare(harness)
    metadata = manifest(result)
    metadata.write_text("[" * 2000 + "0" + "]" * 2000)
    harness.source.unlink()
    with pytest.raises(FileNotFoundError):
        prepare(harness)
    assert metadata.is_file() and Path(result["path"]).is_file()


@pytest.mark.parametrize("payload", [" " * 65537, '{"result":NaN}', '{"result":Infinity}'],
                         ids=["oversized", "nan", "infinity"])
def test_bounded_nonfinite_corrupt_metadata_remains_untouched(harness, payload):
    result = prepare(harness)
    metadata = manifest(result)
    metadata.write_text(payload)
    harness.source.unlink()
    with pytest.raises(FileNotFoundError):
        prepare(harness)
    assert metadata.read_text() == payload


def test_actual_multi_stream_ogg_decodes_first_audio_only(harness, capsys):
    first = harness.source.with_name("first.wav")
    second = harness.source.with_name("second.wav")
    source = harness.source.with_suffix(".ogg")
    timeline = np.arange(4800) / 48000
    sf.write(first, np.column_stack((.2 * np.sin(2 * np.pi * 400 * timeline), np.zeros(4800))),
             48000, subtype="PCM_16")
    sf.write(second, np.column_stack((np.zeros(9600), np.ones(9600) * .8)), 48000, subtype="PCM_16")
    preview_cancellation.run_ffmpeg([str(FFMPEG), "-v", "error", "-nostdin", "-n",
        "-i", str(first), "-i", str(second), "-map", "0:a:0", "-map", "1:a:0",
        "-c:a", "libvorbis", str(source)])
    owned = reference_preparation._OwnedDirectory(harness.root)
    try:
        prepared_pcm = reference_preparation._decode(source, owned, threading.Event())
        prepared_duration = prepared_pcm.stat().st_size / 4 / 48000
    finally:
        owned.cleanup()
    result = harness.cache.prepare(source, digest(source), prepared_duration)
    audio, rate = sf.read(result["path"], always_2d=True)
    assert abs(result["frames"] - prepared_duration * 48000) <= 1
    assert result["durationSeconds"] < .15
    assert np.max(np.abs(audio[:, 0])) > .1
    assert np.max(np.abs(audio[:, 1])) < .005
    with capsys.disabled():
        print(f"REAL_FFMPEG two-stream OGG: selected first audio only, frames={len(audio)}, "
              f"rate={rate}, duration={result['durationSeconds']}")


def test_short_real_ffmpeg_sentinel_retains_extra_frame_then_rejects(harness, monkeypatch, capsys):
    monkeypatch.setattr(harness.module, "MAX_FRAMES", 4800)
    sf.write(harness.source, np.zeros((9600, 2)), 48000, subtype="PCM_16")
    harness.sha = digest(harness.source)
    original = harness.module.run_ffmpeg
    actual_frames = []

    def scaled_sentinel(command):
        command = command.copy()
        command[command.index("-t") + 1] = "0.100020833"
        original(command)
        actual_frames.append(sf.info(command[-1]).frames)

    monkeypatch.setattr(harness.module, "run_ffmpeg", scaled_sentinel)
    with pytest.raises(ValueError, match="frames"):
        prepare(harness)
    assert actual_frames == [4801]
    assert published(harness) == []
    assert_no_staging(harness)
    with capsys.disabled():
        print("REAL_FFMPEG scaled sentinel: limit=4800 frames, decoded=4801, rejected without truncation")


def test_decoder_changed_during_decode_cannot_publish(harness, monkeypatch):
    original = harness.module._decoder_identity
    identities = []

    def changed_decoder(path):
        identities.append(True)
        return original(path) + ("changed" if len(identities) > 1 else "")

    monkeypatch.setattr(harness.module, "_decoder_identity", changed_decoder)
    with pytest.raises(ValueError, match="decoder identity changed"):
        prepare(harness)
    assert published(harness) == []
    assert_no_staging(harness)


def test_copy_mutated_by_decoder_is_not_published(harness, monkeypatch):
    original = harness.module.run_ffmpeg

    def changed_copy(command):
        original(command)
        copied = Path(command[command.index("-i") + 1])
        copied.write_bytes(b"changed copy")

    monkeypatch.setattr(harness.module, "run_ffmpeg", changed_copy)
    with pytest.raises(ValueError, match="copy SHA256 changed"):
        prepare(harness)
    assert digest(harness.source) == harness.sha
    assert published(harness) == []
    assert_no_staging(harness)

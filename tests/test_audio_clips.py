import hashlib
import importlib
import importlib.util
import json
import os
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit.audio import resolve_ffmpeg


def clips_module():
    assert importlib.util.find_spec("sfx_model_kit.audio_clips") is not None, "Clip backend is not implemented"
    return importlib.import_module("sfx_model_kit.audio_clips")


@pytest.fixture
def audio_source(tmp_path):
    assert tmp_path.drive.lower() == "e:"
    rate = 96000
    samples = np.random.default_rng(42).uniform(-1.5, 1.5, (rate, 6)).astype("float32")
    source = tmp_path / "original surround.wav"
    sf.write(source, samples, rate, subtype="FLOAT")

    def file_path(file_id):
        assert file_id == 7
        return source

    service = SimpleNamespace(data_root=tmp_path / "data", file_path=file_path)
    return SimpleNamespace(source=source, samples=samples, rate=rate, service=service)


def assert_no_artifacts(service):
    root = service.data_root / "exports" / "clips"
    assert not root.exists() or list(root.iterdir()) == []


def test_identity_uses_resolved_path_size_and_nanosecond_mtime(audio_source):
    clips = clips_module()
    source = audio_source.source
    stat = source.stat()
    identity = clips.source_identity(source)
    expected = hashlib.sha256(f"{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()
    assert identity == expected
    assert clips.source_identity(source.parent / "." / source.name) == identity
    other = source.with_name("copy.wav")
    other.write_bytes(source.read_bytes())
    os.utime(other, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert clips.source_identity(other) != identity
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
    assert clips.source_identity(source) != identity
    identity = clips.source_identity(source)
    with source.open("ab") as output:
        output.write(b"extra")
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
    assert clips.source_identity(source) != identity


@pytest.mark.parametrize("rate,channels,subtype", [(96000, 6, "FLOAT"), (44100, 1, "PCM_24"), (192000, 2, "FLOAT")])
def test_clip_preserves_original_samples_and_publishes_durable_manifest(audio_source, rate, channels, subtype):
    clips = clips_module()
    source = audio_source.source
    sf.write(source, audio_source.samples[:, :channels], rate, subtype=subtype)
    original, _ = sf.read(source, dtype="float32", always_2d=True)
    before = source.read_bytes()
    identity = clips.source_identity(source)
    start_frame, end_frame = 1235, 72346
    result = clips.AudioClips(audio_source.service).prepare(7, start_frame / rate, end_frame / rate, identity)
    assert set(result) == {"token", "path", "duration", "sampleRate", "channels", "startFrame", "endFrame", "sourceIdentity"}
    path = Path(result["path"])
    assert str(uuid.UUID(result["token"])) == result["token"]
    assert path.parent == audio_source.service.data_root / "exports" / "clips" / result["token"]
    assert path.name == "original surround__clip.wav"
    samples, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    assert sample_rate == result["sampleRate"] == rate
    assert samples.shape == (end_frame - start_frame, channels)
    assert result["channels"] == channels
    assert result["startFrame"] == start_frame and result["endFrame"] == end_frame
    assert result["duration"] == (end_frame - start_frame) / rate
    assert result["sourceIdentity"] == identity
    assert sf.info(path).subtype == "FLOAT"
    np.testing.assert_array_equal(samples, original[start_frame:end_frame])
    manifest = json.loads((path.parent / "artifact.json").read_text(encoding="utf-8"))
    assert manifest["fileName"] == path.name
    assert manifest["bytes"] == path.stat().st_size
    for key in result.keys() - {"path"}:
        assert manifest[key] == result[key]
    assert {child.name for child in path.parent.iterdir()} == {path.name, "artifact.json"}
    again = clips.AudioClips(audio_source.service).prepare(7, 0, 1 / rate, identity)
    assert again["token"] != result["token"]
    assert path.is_file() and source.read_bytes() == before
    assert clips.source_identity(source) == identity


def test_reverse_clip_preserves_channels_and_uses_exact_frames_across_blocks(audio_source):
    clips = clips_module()
    source = audio_source.source
    before = source.read_bytes()
    start, end = 1357, 88192
    result = clips.AudioClips(audio_source.service).prepare(
        7, start / audio_source.rate, end / audio_source.rate, clips.source_identity(source), reverse=True,
    )
    actual, rate = sf.read(result["path"], dtype="float32", always_2d=True)
    assert rate == audio_source.rate and result["reversed"] is True
    assert Path(result["path"]).name.endswith("__reverse.wav")
    np.testing.assert_array_equal(actual, audio_source.samples[start:end][::-1])
    assert source.read_bytes() == before


def test_fractional_bounds_round_to_nearest_end_exclusive_sample(audio_source):
    clips = clips_module()
    result = clips.AudioClips(audio_source.service).prepare(
        7, 10.2 / audio_source.rate, 12.8 / audio_source.rate, clips.source_identity(audio_source.source)
    )
    assert (result["startFrame"], result["endFrame"]) == (10, 13)
    np.testing.assert_array_equal(sf.read(result["path"], dtype="float32", always_2d=True)[0], audio_source.samples[10:13])


@pytest.mark.parametrize("start,end", [
    (-1, .5), (.5, .5), (.6, .5), (0, 1.000001), (1, 2),
    (False, .5), (0, True), (float("nan"), .5), (0, float("inf")),
    (float("-inf"), .5), ("0", .5), (0, ".5"), (None, .5), (0, None),
    (0, 1e-10), (0, 1801), (10**1000, 10**1000 + 1), (0, 1e308),
])
def test_invalid_bounds_rejected_without_artifacts(audio_source, start, end):
    clips = clips_module()
    with pytest.raises(ValueError):
        clips.AudioClips(audio_source.service).prepare(7, start, end, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


@pytest.mark.parametrize("identity", [None, True, 1, {}, "", "stale"])
def test_source_identity_is_required_and_stale_values_rejected(audio_source, identity):
    clips = clips_module()
    with pytest.raises(ValueError, match="identity|changed"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, identity)
    assert_no_artifacts(audio_source.service)


@pytest.mark.parametrize("file_id", [True, False, 0, -1, 7.0, "7", None])
def test_invalid_file_id_rejected(audio_source, file_id):
    clips = clips_module()
    with pytest.raises(ValueError):
        clips.AudioClips(audio_source.service).prepare(file_id, 0, .5, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


def test_missing_identity_argument_rejected(audio_source):
    clips = clips_module()
    with pytest.raises(TypeError):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5)


def test_changed_source_during_read_is_rejected_and_cleaned(audio_source, monkeypatch):
    clips = clips_module()
    original = sf.SoundFile.read
    identity = clips.source_identity(audio_source.source)

    def changed_read(audio, *args, **kwargs):
        block = original(audio, *args, **kwargs)
        stat = audio_source.source.stat()
        os.utime(audio_source.source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
        return block

    monkeypatch.setattr(sf.SoundFile, "read", changed_read)
    with pytest.raises(ValueError, match="changed"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, identity)
    assert_no_artifacts(audio_source.service)


def test_soundfile_reads_are_bounded_and_read_failure_cleans_partial_output(audio_source, monkeypatch):
    clips = clips_module()
    original = sf.SoundFile.read
    reads = []

    def failing_read(audio, frames=-1, *args, **kwargs):
        assert 0 < frames <= 65536
        reads.append(frames)
        if len(reads) == 2:
            raise OSError("injected read failure")
        return original(audio, frames, *args, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "read", failing_read)
    with pytest.raises(OSError, match="injected"):
        clips.AudioClips(audio_source.service).prepare(7, 0, 1, clips.source_identity(audio_source.source))
    assert len(reads) == 2
    assert_no_artifacts(audio_source.service)


def test_output_size_limit_is_checked_before_writing(audio_source, monkeypatch):
    clips = clips_module()
    monkeypatch.setattr(clips, "MAX_OUTPUT_BYTES", 4096)
    with pytest.raises(ValueError, match="limit"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


def test_manifest_failure_removes_output_not_source(audio_source, monkeypatch):
    clips = clips_module()
    original = Path.open
    before = audio_source.source.read_bytes()

    def failing_open(path, *args, **kwargs):
        if path.name.startswith("artifact"):
            assert len(list(path.parent.glob("*__clip.wav"))) == 1
            raise OSError("injected manifest failure")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", failing_open)
    with pytest.raises(OSError, match="injected manifest"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)
    assert audio_source.source.read_bytes() == before


def test_uuid_collision_never_overwrites_or_removes_existing_artifact(audio_source, monkeypatch):
    clips = clips_module()
    identity = clips.source_identity(audio_source.source)
    first = clips.AudioClips(audio_source.service).prepare(7, 0, .5, identity)
    original = Path(first["path"]).read_bytes()
    next_token = uuid.uuid4()
    tokens = iter([uuid.UUID(first["token"]), next_token])
    monkeypatch.setattr(clips.uuid, "uuid4", lambda: next(tokens))
    second = clips.AudioClips(audio_source.service).prepare(7, .5, 1, identity)
    assert second["token"] == str(next_token)
    assert Path(first["path"]).read_bytes() == original


def force_fallback(monkeypatch, source):
    original = sf.SoundFile

    def open_audio(file, *args, **kwargs):
        if Path(file) == source:
            raise RuntimeError("unsupported test source")
        return original(file, *args, **kwargs)

    monkeypatch.setattr(sf, "SoundFile", open_audio)


@pytest.mark.parametrize("reverse", [False, True])
def test_ffmpeg_fallback_preserves_original_surround_samples(audio_source, monkeypatch, reverse):
    clips = clips_module()
    assert resolve_ffmpeg() is not None
    force_fallback(monkeypatch, audio_source.source)
    result = clips.AudioClips(audio_source.service).prepare(7, 1235 / 96000, 72346 / 96000, clips.source_identity(audio_source.source), reverse=reverse)
    assert result["sampleRate"] == 96000 and result["channels"] == 6
    expected = audio_source.samples[1235:72346]
    np.testing.assert_array_equal(sf.read(result["path"], dtype="float32", always_2d=True)[0], expected[::-1] if reverse else expected)
    assert bool(result.get("reversed")) is reverse


def test_real_unsupported_alac_format_uses_lossless_original_decode(audio_source):
    clips = clips_module()
    source = audio_source.source
    sf.write(source, audio_source.samples[:, :2] * .5, 96000, subtype="PCM_24")
    expected, _ = sf.read(source, dtype="float32", always_2d=True)
    compressed = source.with_suffix(".m4a")
    subprocess.run([str(resolve_ffmpeg()), "-v", "error", "-nostdin", "-n", "-i", str(source), "-c:a", "alac", str(compressed)],
                   check=True, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with pytest.raises(RuntimeError):
        sf.info(compressed)
    audio_source.service.file_path = lambda file_id: compressed
    result = clips.AudioClips(audio_source.service).prepare(7, 1235 / 96000, 72346 / 96000, clips.source_identity(compressed))
    assert result["sampleRate"] == 96000 and result["channels"] == 2
    np.testing.assert_array_equal(sf.read(result["path"], dtype="float32", always_2d=True)[0], expected[1235:72346])


@pytest.mark.parametrize("failure", ["timeout", "process", "truncated", "changed"])
def test_ffmpeg_partial_failure_cleans_all_owned_files(audio_source, monkeypatch, failure):
    clips = clips_module()
    force_fallback(monkeypatch, audio_source.source)
    original = subprocess.run
    calls = []

    def failing_run(command, **kwargs):
        assert 0 < kwargs["timeout"] <= 180
        assert "-fs" in command and "-nostdin" in command
        calls.append(command)
        if len(calls) == 1:
            return original(command, **kwargs)
        target = Path(command[-1])
        assert not (target.parent / "artifact.json").exists()
        if failure == "truncated":
            sf.write(target, audio_source.samples[:10], 96000, subtype="FLOAT")
            return subprocess.CompletedProcess(command, 0)
        if failure == "changed":
            result = original(command, **kwargs)
            stat = audio_source.source.stat()
            os.utime(audio_source.source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
            return result
        target.write_bytes(b"partial output")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", failing_run)
    with pytest.raises((ValueError, RuntimeError, subprocess.SubprocessError)):
        clips.AudioClips(audio_source.service).prepare(7, .1, .5, clips.source_identity(audio_source.source))
    assert len(calls) == 2
    assert_no_artifacts(audio_source.service)


def test_ffmpeg_unavailable_rejects_without_artifacts(audio_source, monkeypatch):
    clips = clips_module()
    force_fallback(monkeypatch, audio_source.source)
    monkeypatch.setattr(clips, "resolve_ffmpeg", lambda: None)
    with pytest.raises((FileNotFoundError, RuntimeError), match="FFmpeg"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


@pytest.mark.parametrize("end", [1.000001, 1.1])
def test_ffmpeg_rejects_end_beyond_source_even_with_subsample_overrun(audio_source, monkeypatch, end):
    clips = clips_module()
    force_fallback(monkeypatch, audio_source.source)
    with pytest.raises(ValueError):
        clips.AudioClips(audio_source.service).prepare(7, .5, end, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


def test_ffmpeg_fractional_end_keeps_nearest_sample_semantics(audio_source, monkeypatch):
    clips = clips_module()
    force_fallback(monkeypatch, audio_source.source)
    result = clips.AudioClips(audio_source.service).prepare(7, 10.2 / 96000, 12.2 / 96000, clips.source_identity(audio_source.source))
    assert (result["startFrame"], result["endFrame"]) == (10, 12)
    np.testing.assert_array_equal(sf.read(result["path"], dtype="float32", always_2d=True)[0], audio_source.samples[10:12])


@pytest.mark.parametrize("name,expected", [
    ('bad<>:"|?*name.wav', "bad_______name__clip.wav"),
    ("...wav", "audio__clip.wav"), ("CON.foo.wav", "_CON.foo__clip.wav"),
    ("A" * 150 + ".wav", "A" * 80 + "__clip.wav"), ("声音.wav", "声音__clip.wav"),
])
def test_safe_file_name_is_bounded_and_windows_compatible(name, expected):
    clips = clips_module()
    assert clips._safe_file_name(Path(name)) == expected


@pytest.mark.parametrize("failure", ["write", "sync"])
def test_soundfile_output_failure_cleans_owned_files(audio_source, monkeypatch, failure):
    clips = clips_module()
    before = audio_source.source.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("injected output failure")

    if failure == "write":
        monkeypatch.setattr(sf.SoundFile, "write", fail)
    else:
        monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="injected output"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)
    assert audio_source.source.read_bytes() == before


def test_source_change_during_manifest_sync_prevents_publication(audio_source, monkeypatch):
    clips = clips_module()
    original = os.fsync
    syncs = []

    def changed_sync(descriptor):
        original(descriptor)
        syncs.append(descriptor)
        if len(syncs) == 2:
            stat = audio_source.source.stat()
            os.utime(audio_source.source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))

    monkeypatch.setattr(os, "fsync", changed_sync)
    with pytest.raises(ValueError, match="changed"):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    assert len(syncs) == 2
    assert_no_artifacts(audio_source.service)


def test_uuid_collision_exhaustion_preserves_published_clip(audio_source, monkeypatch):
    clips = clips_module()
    identity = clips.source_identity(audio_source.source)
    first = clips.AudioClips(audio_source.service).prepare(7, 0, .5, identity)
    before = Path(first["path"]).read_bytes()
    monkeypatch.setattr(clips.uuid, "uuid4", lambda: uuid.UUID(first["token"]))
    with pytest.raises(FileExistsError):
        clips.AudioClips(audio_source.service).prepare(7, 0, .5, identity)
    assert Path(first["path"]).read_bytes() == before
    assert (Path(first["path"]).parent / "artifact.json").is_file()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("fallback", [False, True])
def test_nonfinite_selected_samples_rejected_without_daw_artifact(audio_source, monkeypatch, value, fallback):
    clips = clips_module()
    samples = audio_source.samples.copy()
    samples[70000, 3] = value
    sf.write(audio_source.source, samples, audio_source.rate, subtype="FLOAT")
    before = audio_source.source.read_bytes()
    if fallback:
        force_fallback(monkeypatch, audio_source.source)
    with pytest.raises(ValueError, match="finite"):
        clips.AudioClips(audio_source.service).prepare(7, 0, 1, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)
    assert audio_source.source.read_bytes() == before


def test_finite_double_samples_that_overflow_float32_are_rejected(audio_source):
    clips = clips_module()
    samples = audio_source.samples.astype("float64")
    samples[70000, 3] = 1e100
    sf.write(audio_source.source, samples, audio_source.rate, subtype="DOUBLE")
    with pytest.raises(ValueError, match="finite"):
        clips.AudioClips(audio_source.service).prepare(7, 0, 1, clips.source_identity(audio_source.source))
    assert_no_artifacts(audio_source.service)


def test_nonfinite_samples_outside_selection_do_not_affect_finite_clip(audio_source):
    clips = clips_module()
    samples = audio_source.samples.copy()
    samples[70000, 3] = float("nan")
    sf.write(audio_source.source, samples, audio_source.rate, subtype="FLOAT")
    result = clips.AudioClips(audio_source.service).prepare(7, 0, .5, clips.source_identity(audio_source.source))
    np.testing.assert_array_equal(sf.read(result["path"], dtype="float32", always_2d=True)[0], samples[:48000])

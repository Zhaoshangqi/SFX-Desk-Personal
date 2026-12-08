import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import threading

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio_clips, desktop_service, pitch_shift, preview_cancellation, region_preview, waveform_preview
from sfx_model_kit.active_audio_ranges import detect_active_audio_ranges
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


IDENTITY = "a" * 64
REAL_POPEN = subprocess.Popen


@pytest.fixture
def region_case(tmp_path, monkeypatch):
    assert tmp_path.drive.upper() == "E:"
    service = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    service.data_root = tmp_path / "profile"
    service.preview_lock = threading.Lock()
    directory = service.data_root / "cache/previews"
    directory.mkdir(parents=True)
    proxy = directory / (IDENTITY + ".v3.wav")
    frames = np.arange(192000, dtype=np.int32)
    samples = np.column_stack((frames % 65536 - 32768, 32767 - frames % 65536)).astype(np.int16)
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    result = {"path": str(proxy), "sourceIdentity": IDENTITY, "fileId": 1,
              "duration": 4.0, "sampleRate": 44100, "channels": 4,
              "peaks": [1.0], "channelPeaks": [[1.0]] * 4}
    metadata = proxy.with_suffix(".json")
    metadata.write_text(json.dumps({"version": 3, "result": result,
                                   "bytes": proxy.stat().st_size,
                                   "modifiedNs": proxy.stat().st_mtime_ns}), encoding="utf8")

    def forbidden(*args, **kwargs):
        pytest.fail("Region audition touched original source, decoder, durable export, or fallback")

    monkeypatch.setattr(service, "file_path", forbidden)
    monkeypatch.setattr(service, "_preview", forbidden)
    monkeypatch.setattr(audio_clips, "source_identity", forbidden)
    monkeypatch.setattr(audio_clips.AudioClips, "prepare", forbidden)
    monkeypatch.setattr(desktop_service, "resolve_ffmpeg", forbidden)
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    yield service, proxy, metadata, samples
    assert not (service.data_root / "exports").exists()
    assert not list(service.data_root.rglob("*.partial*"))


def audition(service, start=0.125, end=2.75, **params):
    return service.preview(**{"file_id": 1, "phase": "region", "source_identity": IDENTITY,
                              "start": start, "end": end, **params})


def expected_region_name(directory):
    namespace = os.path.normcase(os.path.abspath(directory))
    identity = hashlib.sha256(f"{namespace}\0{IDENTITY}".encode("utf8")).hexdigest()
    return f"region-v2-{identity}-6000-132000.wav"


def refresh_proxy_stamp(proxy, metadata):
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload.update(bytes=proxy.stat().st_size, modifiedNs=proxy.stat().st_mtime_ns)
    metadata.write_text(json.dumps(payload), encoding="utf8")


def expected_audition_samples(samples):
    expected = samples.copy()
    fade_frames = min(240, (len(samples) + 1) // 2)
    ramp = np.linspace(0, 1, fade_frames)[:, None]
    expected[:fade_frames] = np.rint(samples[:fade_frames] * ramp).astype(np.int16)
    expected[-fade_frames:] = np.rint(samples[-fade_frames:] * ramp[::-1]).astype(np.int16)
    return expected


def test_region_fades_nonzero_hard_cut_endpoints_to_zero(region_case):
    service, proxy, metadata, samples = region_case
    before = proxy.read_bytes(), metadata.read_bytes()
    selected = samples[6000:132000]
    np.testing.assert_array_equal(selected[0], [-26768, 26767])
    np.testing.assert_array_equal(selected[-1], [-31841, 31840])
    result = audition(service)
    actual, rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert rate == 48000 and actual.shape == selected.shape
    np.testing.assert_array_equal(actual[[0, -1]], np.zeros((2, 2), dtype=np.int16))
    np.testing.assert_array_equal(actual[240:-240], selected[240:-240])
    assert (proxy.read_bytes(), metadata.read_bytes()) == before


def test_reverse_audition_reverses_selected_frames_and_has_a_distinct_cache_key(region_case):
    service, proxy, metadata, samples = region_case
    before = proxy.read_bytes(), metadata.read_bytes()
    forward, reverse = audition(service), audition(service, reverse=True)
    assert reverse["reversed"] is True
    assert reverse["previewPath"] != forward["previewPath"]
    actual, rate = sf.read(reverse["previewPath"], dtype="int16", always_2d=True)
    assert rate == 48000
    np.testing.assert_array_equal(actual, expected_audition_samples(samples[6000:132000][::-1]))
    assert audition(service, reverse=True) == reverse
    assert (proxy.read_bytes(), metadata.read_bytes()) == before


def test_interior_block_skips_fade_array_allocation(monkeypatch):
    from sfx_model_kit import region_preview

    block = np.tile([12345, -23456], (65536, 1)).astype(np.int16)
    before = block.copy()
    monkeypatch.setattr(region_preview.np, "arange", lambda *args, **kwargs: pytest.fail("Allocated interior fade"))
    region_preview._declick(block, 65536, 200000)
    np.testing.assert_array_equal(block, before)


def test_region_preserves_stereo_pcm_interior_without_source_or_preview_lock(region_case, monkeypatch):
    service, proxy, metadata, samples = region_case
    original_read = sf.SoundFile.read
    reads = []

    def bounded_read(audio, frames=-1, *args, **kwargs):
        assert 0 < frames <= 65536
        reads.append(frames)
        return original_read(audio, frames, *args, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "read", bounded_read)
    service.preview_lock = None
    result = audition(service)
    assert result == {"previewPath": result["previewPath"], "duration": 2.625,
                      "sourceIdentity": IDENTITY, "fileId": 1, "startFrame": 6000,
                      "endFrame": 132000, "sampleRate": 48000, "channels": 2}
    assert sum(reads) == 126000
    path = Path(result["previewPath"])
    assert path.is_relative_to(service.data_root / "cache") and path != proxy
    with sf.SoundFile(path) as audio:
        assert (audio.format, audio.subtype, audio.frames) == ("WAV", "PCM_16", 126000)
        actual = original_read(audio, dtype="int16", always_2d=True)
    np.testing.assert_array_equal(actual, expected_audition_samples(samples[6000:132000]))
    np.testing.assert_array_equal(actual[240:-240], samples[6240:131760])


@pytest.mark.parametrize("frames", [1, 2, 3, 4, 5, 239, 240, 241, 478, 479, 480, 481, 1001,
                                    65535, 65536, 65537, 65655, 65775, 131073])
def test_region_fade_is_symmetric_duration_adapted_and_block_independent(region_case, frames):
    service, proxy, metadata, samples = region_case
    samples[:] = [23900, -11950]
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    result = audition(service, 6000 / 48000, (6000 + frames) / 48000)
    actual, rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert actual.shape == (frames, 2) and rate == 48000
    assert (result["startFrame"], result["endFrame"], result["duration"]) == (6000, 6000 + frames, frames / 48000)
    np.testing.assert_array_equal(actual, expected_audition_samples(samples[6000:6000 + frames]))
    np.testing.assert_array_equal(actual, actual[::-1])
    np.testing.assert_array_equal(actual[[0, -1]], np.zeros((2, 2), dtype=np.int16))
    assert np.all(np.diff(actual[:(frames + 1) // 2, 0].astype(np.int32)) >= 0)
    assert np.all(np.diff(actual[:(frames + 1) // 2, 1].astype(np.int32)) <= 0)
    if frames > 480:
        np.testing.assert_array_equal(actual[240:-240], samples[6240:6000 + frames - 240])
        assert np.max(np.abs(np.diff(actual.astype(np.int32), axis=0)), axis=0).tolist() == [100, 50]


@pytest.mark.parametrize("levels", [(0, 32767), (-32768, 0), (0, 0), (1, -1)])
def test_region_fade_preserves_channel_isolation_silence_and_pcm16_range(region_case, levels):
    service, proxy, metadata, samples = region_case
    samples[:] = levels
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    result = audition(service)
    actual, _ = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    np.testing.assert_array_equal(actual, expected_audition_samples(samples[6000:132000]))
    assert np.all(np.abs(actual.astype(np.int32)) <= np.abs(np.array(levels, dtype=np.int32)))


def test_region_v2_does_not_reuse_or_modify_legacy_hard_cut_cache(region_case):
    service, proxy, metadata, samples = region_case
    legacy = proxy.parent / f"region-v1-{IDENTITY}-6000-132000.wav"
    sf.write(legacy, samples[6000:132000], 48000, subtype="PCM_16")
    legacy_result = {"previewPath": str(legacy), "duration": 2.625, "sourceIdentity": IDENTITY,
                     "fileId": 1, "startFrame": 6000, "endFrame": 132000, "sampleRate": 48000, "channels": 2}
    legacy_receipt = legacy.with_suffix(".json")
    legacy_receipt.write_text(json.dumps({
        "version": 1, "result": legacy_result,
        "proxy": {"path": str(proxy), "bytes": proxy.stat().st_size, "modifiedNs": proxy.stat().st_mtime_ns},
        "bytes": legacy.stat().st_size, "modifiedNs": legacy.stat().st_mtime_ns,
    }), encoding="utf8")
    before = legacy.read_bytes(), legacy_receipt.read_bytes()
    result = audition(service)
    path = Path(result["previewPath"])
    assert path.name == expected_region_name(proxy.parent)
    assert json.loads(path.with_suffix(".json").read_text(encoding="utf8"))["version"] == 2
    actual, _ = sf.read(path, dtype="int16", always_2d=True)
    np.testing.assert_array_equal(actual, expected_audition_samples(samples[6000:132000]))
    assert (legacy.read_bytes(), legacy_receipt.read_bytes()) == before


def test_region_cache_is_deterministic_and_does_not_copy_on_hit(region_case, monkeypatch):
    service, proxy, metadata, samples = region_case
    first = audition(service)
    path = Path(first["previewPath"])
    stamp = path.stat().st_mtime_ns
    monkeypatch.setattr(sf.SoundFile, "read", lambda *args, **kwargs: pytest.fail("Cache hit recopied samples"))
    assert audition(service) == first
    assert audition(service, start=0.125 + 0.1 / 48000, end=2.75 + 0.1 / 48000) == first
    assert path.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("relocation", ["copy", "move"])
def test_first_region_after_relocation_uses_fresh_namespace_and_preserves_proxy(region_case, tmp_path, monkeypatch, relocation):
    service, proxy, metadata, samples = region_case
    original_root = service.data_root
    previous = audition(service)
    previous_path = Path(previous["previewPath"])
    original_files = {path.relative_to(original_root): path.read_bytes() for path in original_root.rglob("*") if path.is_file()}
    destination_root = tmp_path / "移动 后的新包" / "profile"
    assert destination_root.resolve().is_relative_to(tmp_path.resolve())
    destination_root.parent.mkdir()
    if relocation == "copy":
        shutil.copytree(original_root, destination_root)
    else:
        assert original_root.resolve().is_relative_to(tmp_path.resolve())
        original_root.rename(destination_root)
    service.data_root = destination_root
    current_proxy = destination_root / proxy.relative_to(original_root)
    current_metadata = current_proxy.with_suffix(".json")
    payload = json.loads(current_metadata.read_text(encoding="utf8"))
    payload["result"]["path"] = str(current_proxy)
    payload.update(bytes=current_proxy.stat().st_size, modifiedNs=current_proxy.stat().st_mtime_ns)
    current_metadata.write_text(json.dumps(payload), encoding="utf8")
    before = current_proxy.read_bytes(), current_proxy.stat().st_mtime_ns, current_metadata.read_bytes()
    stale_region = destination_root / previous_path.relative_to(original_root)
    stale_receipt = stale_region.with_suffix(".json")
    stale_before = stale_region.read_bytes(), stale_receipt.read_bytes()

    result = audition(service)

    current_region = Path(result["previewPath"])
    assert current_region.parent == current_proxy.parent
    assert current_region.name == expected_region_name(current_proxy.parent)
    assert current_region.name != stale_region.name
    assert len(current_region.name) == len(stale_region.name)
    assert result["sourceIdentity"] == IDENTITY
    np.testing.assert_array_equal(sf.read(current_region, dtype="int16", always_2d=True)[0],
                                  expected_audition_samples(samples[6000:132000]))
    stamp = current_region.stat().st_mtime_ns
    monkeypatch.setattr(sf.SoundFile, "read", lambda *args, **kwargs: pytest.fail("Repeat region request recopied samples"))
    assert audition(service) == result
    assert current_region.stat().st_mtime_ns == stamp
    assert (current_proxy.read_bytes(), current_proxy.stat().st_mtime_ns, current_metadata.read_bytes()) == before
    assert (stale_region.read_bytes(), stale_receipt.read_bytes()) == stale_before
    if relocation == "copy":
        assert original_files == {path.relative_to(original_root): path.read_bytes() for path in original_root.rglob("*") if path.is_file()}
    else:
        assert not original_root.exists()


@pytest.mark.parametrize("start,end", [(0, 1 / 48000), (3.999, 4), (2.5 / 48000, 5.5 / 48000)])
def test_region_uses_nearest_sample_ties_even_end_exclusive(region_case, start, end):
    result = audition(region_case[0], start, end)
    assert (result["startFrame"], result["endFrame"]) == (round(start * 48000), round(end * 48000))
    assert result["duration"] == (result["endFrame"] - result["startFrame"]) / 48000


@pytest.mark.parametrize("params", [
    {"source_identity": None}, {"source_identity": ""}, {"source_identity": "../bad"},
    {"source_identity": "A" * 64}, {"source_identity": []}, {"source_identity": "b" * 64},
    {"file_id": 0}, {"file_id": True}, {"file_id": 1.0}, {"file_id": 2},
    {"start": None}, {"start": True}, {"start": "0"}, {"start": -1},
    {"end": float("inf")}, {"end": float("nan")}, {"end": 10**400},
    {"start": 2, "end": 1}, {"start": 1, "end": 1},
    {"start": 0, "end": 0.1 / 48000}, {"end": 4.0000001},
    {"start": 0, "end": 1800.00001}, {"start": 1e300, "end": 1e301},
])
def test_invalid_identity_and_ranges_fail_closed_before_creating_region(region_case, params):
    service = region_case[0]
    before = set(service.data_root.rglob("*"))
    with pytest.raises(ValueError):
        audition(service, **params)
    assert set(service.data_root.rglob("*")) == before


@pytest.mark.parametrize("fault", ["missing", "missing_metadata", "path", "identity", "fileId", "bytes", "mtime",
                                  "duration", "mono", "rate", "float", "truncated", "metadata_shape"])
def test_invalid_complete_proxy_never_falls_through(region_case, fault):
    service, proxy, metadata, samples = region_case
    payload = json.loads(metadata.read_text(encoding="utf8"))
    if fault == "missing":
        proxy.unlink()
    elif fault == "missing_metadata":
        metadata.unlink()
    elif fault == "bytes":
        proxy.write_bytes(proxy.read_bytes() + b"bad")
    elif fault == "mtime":
        os.utime(proxy, ns=(proxy.stat().st_atime_ns, proxy.stat().st_mtime_ns + 1000000))
    elif fault == "metadata_shape":
        metadata.write_text("[]", encoding="utf8")
    elif fault in ("mono", "rate", "float", "truncated"):
        sf.write(proxy, samples[:, :1] if fault == "mono" else samples,
                 44100 if fault == "rate" else 48000, subtype="FLOAT" if fault == "float" else "PCM_16")
        if fault == "truncated":
            with proxy.open("rb+") as stream:
                stream.truncate(100)
        refresh_proxy_stamp(proxy, metadata)
    else:
        payload["result"][fault] = {"path": str(proxy.parent / "outside.wav"), "identity": "b" * 64,
                                    "fileId": 2, "duration": 9.0}[fault]
        if fault == "identity":
            payload["result"]["sourceIdentity"] = "b" * 64
        metadata.write_text(json.dumps(payload), encoding="utf8")
    with pytest.raises(ValueError):
        audition(service)
    assert not list(service.data_root.rglob("*region*wav"))


@pytest.mark.parametrize("fault", ["bytes", "format", "duration", "receipt", "version", "proxy_revision", "proxy_missing",
                                  "missing_cached_wav", "missing_receipt"])
def test_bad_cached_region_is_rejected_and_removed(region_case, fault):
    service, proxy, metadata, samples = region_case
    result = audition(service)
    cached = Path(result["previewPath"])
    receipt = cached.with_suffix(".json")
    if fault == "bytes":
        cached.write_bytes(b"not a wave")
    elif fault in ("format", "duration"):
        sf.write(cached, samples[:126000 if fault == "format" else 120000], 48000,
                 subtype="FLOAT" if fault == "format" else "PCM_16")
    elif fault == "receipt":
        receipt.write_text("[]", encoding="utf8")
    elif fault == "version":
        payload = json.loads(receipt.read_text(encoding="utf8"))
        payload["version"] = 1
        receipt.write_text(json.dumps(payload), encoding="utf8")
    elif fault == "proxy_missing":
        proxy.unlink()
    elif fault == "missing_cached_wav":
        cached.unlink()
    elif fault == "missing_receipt":
        receipt.unlink()
    else:
        os.utime(proxy, ns=(proxy.stat().st_atime_ns, proxy.stat().st_mtime_ns + 1000000))
        refresh_proxy_stamp(proxy, metadata)
    with pytest.raises(ValueError):
        audition(service)
    assert not cached.exists() and not receipt.exists()


@pytest.mark.parametrize("action", ["cancel", "revision", "short_read"])
def test_interrupted_copy_cleans_up_without_publish(region_case, monkeypatch, action):
    service, proxy, metadata, samples = region_case
    original = sf.SoundFile.read
    context = RequestContext()

    def interrupted(audio, *args, **kwargs):
        block = original(audio, *args, **kwargs)
        if action == "cancel":
            context.cancel()
        elif action == "revision":
            os.utime(proxy, ns=(proxy.stat().st_atime_ns, proxy.stat().st_mtime_ns + 1000000))
            refresh_proxy_stamp(proxy, metadata)
        else:
            return block[:0]
        return block

    monkeypatch.setattr(sf.SoundFile, "read", interrupted)
    with request_context(context), pytest.raises(RequestCancelled if action == "cancel" else ValueError):
        audition(service)
    assert not context.committed
    assert not list(service.data_root.rglob("*region*wav"))


@pytest.mark.parametrize("warm", [False, True])
def test_cancellation_at_commit_does_not_publish_or_destroy_valid_hit(region_case, monkeypatch, warm):
    from sfx_model_kit import region_preview

    service = region_case[0]
    cached = audition(service) if warm else None
    context = RequestContext()

    def cancelled_commit():
        context.cancel()
        context.commit()

    monkeypatch.setattr(region_preview, "commit", cancelled_commit)
    with request_context(context), pytest.raises(RequestCancelled):
        audition(service)
    assert not context.committed
    assert bool(list(service.data_root.rglob("*region*wav"))) == warm
    if warm:
        assert Path(cached["previewPath"]).exists()


def test_region_calls_complete_preview_validator_on_cold_and_warm_requests(region_case, monkeypatch):
    calls = []
    original = waveform_preview.read_complete_preview

    def read(directory, identity, file_id):
        calls.append((directory, identity, file_id))
        return original(directory, identity, file_id)

    monkeypatch.setattr(waveform_preview, "read_complete_preview", read)
    audition(region_case[0])
    assert calls
    calls.clear()
    audition(region_case[0])
    assert calls and all(identity == IDENTITY and file_id == 1 for directory, identity, file_id in calls)


@pytest.mark.parametrize("phase", ["complete", "waveform"])
def test_non_region_phase_cannot_silently_ignore_selection_bounds(region_case, phase):
    with pytest.raises(ValueError, match="region phase"):
        audition(region_case[0], phase=phase)


@pytest.mark.parametrize("target", ["proxy", "metadata", "region", "cache"])
def test_linked_cache_paths_are_rejected_before_any_audio_open(region_case, monkeypatch, target):
    service, proxy, metadata, samples = region_case
    candidate = {"proxy": proxy, "metadata": metadata, "cache": proxy.parent,
                 "region": proxy.parent / expected_region_name(proxy.parent)}[target]
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == candidate or original(path))
    monkeypatch.setattr(sf, "SoundFile", lambda *args, **kwargs: pytest.fail("Opened linked preview"))
    with pytest.raises(ValueError, match="links"):
        audition(service)


def test_network_cache_root_is_rejected_before_stat_or_read(region_case, monkeypatch):
    from sfx_model_kit import region_preview

    service = region_case[0]
    monkeypatch.setattr(region_preview, "is_network_source", lambda path: True)
    monkeypatch.setattr(waveform_preview, "read_complete_preview", lambda *args: pytest.fail("Read remote proxy"))
    with pytest.raises(ValueError, match="local"):
        audition(service)


def test_existing_output_resource_guard_is_applied_before_proxy_access(region_case, monkeypatch):
    monkeypatch.setattr(audio_clips, "MAX_OUTPUT_BYTES", 4096)
    monkeypatch.setattr(waveform_preview, "read_complete_preview", lambda *args: pytest.fail("Read before resource guard"))
    with pytest.raises(ValueError, match="output byte limit"):
        audition(region_case[0])


@pytest.mark.parametrize("subtype,channels,rate", [("PCM_24", 2, 48000), ("PCM_16", 1, 48000), ("PCM_16", 2, 44100)])
def test_cache_header_is_validated_even_with_matching_receipt_stamp(region_case, subtype, channels, rate):
    service, proxy, metadata, samples = region_case
    result = audition(service)
    cached = Path(result["previewPath"])
    receipt = cached.with_suffix(".json")
    sf.write(cached, samples[:126000, :channels], rate, subtype=subtype)
    payload = json.loads(receipt.read_text(encoding="utf8"))
    payload.update(bytes=cached.stat().st_size, modifiedNs=cached.stat().st_mtime_ns)
    receipt.write_text(json.dumps(payload), encoding="utf8")
    with pytest.raises(ValueError):
        audition(service)
    assert not cached.exists() and not receipt.exists()


def test_write_failure_after_wav_publish_removes_owned_files(region_case, monkeypatch):
    original = Path.replace

    def fail_receipt(path, target):
        if path.name.endswith(".partial.json"):
            raise OSError("synthetic receipt publish failure")
        return original(path, target)

    monkeypatch.setattr(Path, "replace", fail_receipt)
    with pytest.raises(ValueError, match="publish failure"):
        audition(region_case[0])
    assert not list(region_case[0].data_root.rglob("*region*"))


def test_already_cancelled_region_touches_no_cache(region_case, monkeypatch):
    context = RequestContext()
    context.cancel()
    monkeypatch.setattr(waveform_preview, "read_complete_preview", lambda *args: pytest.fail("Read cancelled preview"))
    with request_context(context), pytest.raises(RequestCancelled):
        audition(region_case[0])


def test_removed_original_can_audition_loaded_snapshot_but_cannot_prepare_export(tmp_path):
    service = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    service.data_root = tmp_path / "profile"
    service.preview_lock = threading.Lock()
    original = tmp_path / "original.wav"
    sf.write(original, np.zeros((48000, 2), dtype=np.int16), 48000, subtype="PCM_16")
    service.file_path = lambda file_id: original
    loaded = service.preview(1)
    original.unlink()
    result = audition(service, 0.25, 0.75, source_identity=loaded["sourceIdentity"])
    assert result["duration"] == 0.5
    with pytest.raises((FileNotFoundError, ValueError)):
        audio_clips.AudioClips(service).prepare(1, 0.25, 0.75, loaded["sourceIdentity"])
    assert not (service.data_root / "exports").exists()


@pytest.mark.parametrize("invalid_file_id", [True, 1.0])
def test_complete_proxy_metadata_requires_integer_file_id(region_case, invalid_file_id):
    service, proxy, metadata, samples = region_case
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["fileId"] = invalid_file_id
    metadata.write_text(json.dumps(payload), encoding="utf8")
    with pytest.raises(ValueError):
        audition(service)
    assert not list(service.data_root.rglob("*region*"))


def test_snapshot_end_accepts_quarter_frame_shorter_proxy(region_case):
    service, proxy, metadata, samples = region_case
    snapshot_duration = len(samples) / 48000 + 0.25 / 48000
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["duration"] = snapshot_duration
    metadata.write_text(json.dumps(payload), encoding="utf8")
    result = audition(service, 3.5, snapshot_duration)
    assert (result["startFrame"], result["endFrame"], result["duration"]) == (168000, 192000, 0.5)
    np.testing.assert_array_equal(sf.read(result["previewPath"], dtype="int16", always_2d=True)[0],
                                  expected_audition_samples(samples[168000:]))
    assert audition(service, 3.5, snapshot_duration) == result


@pytest.mark.parametrize("start, expected_ranges", [(0.0, 2), (3.5, 1)])
def test_activity_at_snapshot_end_accepts_one_frame_shorter_proxy(region_case, start, expected_ranges):
    service, proxy, metadata, samples = region_case
    samples[:] = 0
    samples[24000:43200] = 16384
    samples[180000:189600] = 16384
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    snapshot_duration = (len(samples) + 0.75) / 48000
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["duration"] = snapshot_duration
    metadata.write_text(json.dumps(payload), encoding="utf8")
    original = proxy.read_bytes(), metadata.read_bytes()

    result = audition(service, start, snapshot_duration, active_threshold_dbfs=-50)
    aligned = audition(service, start, len(samples) / 48000, active_threshold_dbfs=-50)

    assert result == aligned
    assert result["endFrame"] == len(samples)
    assert result["duration"] == len(samples) / 48000 - start
    assert len(result["activeRanges"]) == expected_ranges
    assert all(0 < begin < end <= result["duration"] for begin, end in result["activeRanges"])
    assert (proxy.read_bytes(), metadata.read_bytes()) == original


def test_activity_at_snapshot_end_accepts_transport_roundoff(region_case):
    service, proxy, metadata, _ = region_case
    frames = 1229497
    duration = frames / 48000
    sf.write(proxy, np.zeros((frames, 2), dtype=np.int16), 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["duration"] = duration
    metadata.write_text(json.dumps(payload), encoding="utf8")

    result = audition(service, 0, math.nextafter(duration, math.inf), active_threshold_dbfs=-50)

    assert (result["endFrame"], result["duration"], result["activeRanges"]) == (frames, duration, [])


def test_activity_full_playback_uses_real_96khz_preview_after_transport_roundoff(tmp_path):
    service = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    service.data_root = tmp_path / "profile"
    service.preview_lock = threading.Lock()
    source = tmp_path / "transport-eof.wav"
    frames, rate = 2458994, 96000
    samples = np.zeros((frames, 2), dtype=np.int16)
    for start in (2, 12, 23):
        samples[start * rate:(start + 1) * rate] = 16384
    sf.write(source, samples, rate, subtype="PCM_16")
    source_stamp = source.stat().st_mtime_ns
    service.file_path = lambda file_id: source

    preview = service.preview(1)
    displayed_end = math.nextafter(preview["duration"], math.inf)
    region = service.preview(1, phase="region", start=0, end=displayed_end,
                             source_identity=preview["sourceIdentity"], active_threshold_dbfs=-50)

    assert preview["duration"] == frames / rate
    assert region["endFrame"] == sf.info(preview["path"]).frames == frames // 2
    assert len(region["activeRanges"]) == 3
    for pulse, (begin, end) in zip((2, 12, 23), region["activeRanges"]):
        assert pulse - .05 <= begin <= pulse
        assert pulse + 1 <= end <= pulse + 1.05
    assert source.stat().st_mtime_ns == source_stamp
    assert not (service.data_root / "exports").exists()


@pytest.mark.parametrize("snapshot_offset,end_offset", [(-0.25, 0), (0.25, 0.35), (0.75, 0.65), (0.75, 0.85)])
def test_snapshot_end_rejects_beyond_snapshot_or_rounded_proxy_frames(region_case, snapshot_offset, end_offset):
    service, proxy, metadata, samples = region_case
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["duration"] = len(samples) / 48000 + snapshot_offset / 48000
    metadata.write_text(json.dumps(payload), encoding="utf8")
    with pytest.raises(ValueError, match="range exceeds"):
        audition(service, 3.5, len(samples) / 48000 + end_offset / 48000)
    assert not list(service.data_root.rglob("*region*"))


def test_snapshot_end_rejects_selection_containing_only_the_missing_frame(region_case):
    service, proxy, metadata, samples = region_case
    snapshot_duration = (len(samples) + 0.75) / 48000
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"]["duration"] = snapshot_duration
    metadata.write_text(json.dumps(payload), encoding="utf8")
    with pytest.raises(ValueError, match="range exceeds"):
        audition(service, len(samples) / 48000, snapshot_duration, active_threshold_dbfs=-50)
    assert not list(proxy.parent.glob("region-*.wav"))


def _original_channels(metadata, channels):
    payload = json.loads(metadata.read_text(encoding="utf8"))
    payload["result"].update(channels=channels, channelPeaks=[[1.0]] * channels)
    metadata.write_text(json.dumps(payload), encoding="utf8")


def test_explicit_default_settings_reuse_legacy_cache_without_active_analysis(region_case, monkeypatch):
    service, proxy, _, _ = region_case
    raw = audition(service)
    wav = Path(raw["previewPath"])
    original = wav.read_bytes(), wav.with_suffix(".json").read_bytes()
    monkeypatch.setattr(sf.SoundFile, "read", lambda *args, **kwargs: pytest.fail("Default cache hit read samples"))

    assert audition(service, pitch_semitones=-0.0, channel="all", active_threshold_dbfs=None) == raw
    assert "activeRanges" not in raw and wav.name == expected_region_name(proxy.parent)
    assert (wav.read_bytes(), wav.with_suffix(".json").read_bytes()) == original


@pytest.mark.parametrize(("channel", "index"), [("left", 0), ("right", 1)])
@pytest.mark.parametrize("reverse", [False, True])
def test_stereo_source_channel_golden_samples_have_exactly_one_fade(region_case, channel, index, reverse):
    service, proxy, metadata, samples = region_case
    _original_channels(metadata, 2)
    original = proxy.read_bytes(), metadata.read_bytes()
    result = audition(service, channel=channel, reverse=reverse)
    selected = samples[6000:132000, index:index + 1]
    if reverse:
        selected = selected[::-1]
    actual, rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert rate == 48000 and actual.shape == (126000, 2)
    np.testing.assert_array_equal(actual, expected_audition_samples(np.repeat(selected, 2, axis=1)))
    path = Path(result["previewPath"])
    assert path != Path(audition(service, reverse=reverse)["previewPath"])
    receipt = json.loads(path.with_suffix(".json").read_text(encoding="utf8"))
    assert receipt["version"] == 3
    assert receipt["transform"] == {"pitchSemitones": 0, "channel": channel, "reverse": reverse}
    assert audition(service, channel=channel, reverse=reverse) == result
    assert (proxy.read_bytes(), metadata.read_bytes()) == original


@pytest.mark.parametrize("channels", [1, 4, 6])
def test_stereo_proxy_does_not_prove_original_channel_layout(region_case, channels):
    service, proxy, metadata, _ = region_case
    _original_channels(metadata, channels)
    assert sf.info(proxy).channels == 2
    with pytest.raises(ValueError, match="exactly two original channels"):
        audition(service, channel="left")
    assert not list(proxy.parent.glob("region-*"))


def test_activity_is_opt_in_local_reversed_and_uses_played_channel(region_case):
    service, proxy, metadata, samples = region_case
    _original_channels(metadata, 2)
    samples[:] = 0
    samples[12000:14400, 0] = 12000
    samples[45600:48000, 1] = -24000
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    raw = audition(service, .125, 1.125, channel="left", reverse=True)
    active = audition(service, .125, 1.125, channel="left", reverse=True, active_threshold_dbfs=-35)
    silent = audition(service, .125, 1.125, channel="left", reverse=True, active_threshold_dbfs=-5)

    assert active == {**raw, "activeRanges": [[.80, .90]]}
    assert silent == {**raw, "activeRanges": []}
    assert "activeRanges" not in audition(service, .125, 1.125, channel="left", reverse=True)
    entire = audition(service, .125, 1.125, reverse=True, active_threshold_dbfs=-35)
    assert entire["activeRanges"] == [[.10, .20], [.80, .90]]
    assert len(list(proxy.parent.glob("region-*.wav"))) == 2


def _tone_hz(samples):
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return np.argmax(spectrum) * 48000 / len(samples)


@pytest.mark.parametrize(("channel", "reverse", "semitones"), [
    ("all", False, 12), ("left", True, -12), ("right", True, 12),
])
def test_real_pitch_golden_spectrum_frames_and_posttransform_activity(
    region_case, monkeypatch, channel, reverse, semitones,
):
    service, proxy, metadata, samples = region_case
    _original_channels(metadata, 2)
    time = np.arange(len(samples)) / 48000
    samples[:, 0] = np.rint(16000 * np.sin(2 * np.pi * 400 * time))
    samples[:, 1] = np.rint(12000 * np.sin(2 * np.pi * 600 * time))
    samples[time < .90, 0] = 0
    samples[time > 1.85, 1] = 0
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    monkeypatch.setattr(subprocess, "Popen", REAL_POPEN)

    start, end = 12000, 108137
    options = dict(channel=channel, reverse=reverse, pitch_semitones=semitones, active_threshold_dbfs=-32)
    pitched = audition(service, start / 48000, end / 48000, **options)
    path = Path(pitched["previewPath"])
    assert pitched["startFrame"] == start and pitched["endFrame"] == end
    assert pitched["duration"] == (end - start) / 48000
    with sf.SoundFile(path) as wav:
        assert (wav.format, wav.subtype, wav.samplerate, wav.channels, wav.frames) == (
            "WAV", "PCM_16", 48000, 2, end - start,
        )
        actual = wav.read(dtype="int16", always_2d=True)
    np.testing.assert_array_equal(actual[[0, -1]], 0)
    factor = 2 ** (semitones / 12)
    expected = [400, 600] if channel == "all" else [400 if channel == "left" else 600] * 2
    assert [_tone_hz(actual[30000:60000, i]) for i in (0, 1)] == pytest.approx(
        [frequency * factor for frequency in expected], abs=4,
    )
    if channel != "all":
        np.testing.assert_array_equal(actual[:, 0], actual[:, 1])
    assert pitched["activeRanges"] == [list(pair) for pair in detect_active_audio_ranges(path, threshold_dbfs=-32)]
    assert pitched["activeRanges"]
    raw = audition(service, start / 48000, end / 48000, channel=channel, reverse=reverse)
    assert raw["previewPath"] != pitched["previewPath"]
    assert raw.get("activeRanges") is None
    if channel == "right":
        assert pitched["activeRanges"][0][0] > .2  # Silent source tail plays first.
    monkeypatch.setattr(pitch_shift, "pitch_shift_wav", lambda *args: pytest.fail("Warm analysis rerendered pitch"))
    assert audition(service, start / 48000, end / 48000, **options) == pitched


def test_pitch_combination_on_silent_channel_returns_an_empty_range_list(region_case, monkeypatch):
    service, proxy, metadata, samples = region_case
    _original_channels(metadata, 2)
    samples[:, 1] = 0
    sf.write(proxy, samples, 48000, subtype="PCM_16")
    refresh_proxy_stamp(proxy, metadata)
    monkeypatch.setattr(subprocess, "Popen", REAL_POPEN)

    result = audition(service, channel="right", reverse=True, pitch_semitones=3.5, active_threshold_dbfs=-60)
    assert result["activeRanges"] == []
    np.testing.assert_array_equal(sf.read(result["previewPath"], dtype="int16")[0], 0)


def test_pitch_gets_unfaded_reversed_mono_crop_and_pcm_output_is_faded_once(region_case, monkeypatch):
    service, proxy, metadata, samples = region_case
    _original_channels(metadata, 2)
    selected = samples[6000:132000, 1:2][::-1]
    calls = []

    def identity_render(source, target, semitones):
        with sf.SoundFile(source) as staged:
            assert (staged.subtype, staged.channels, staged.samplerate) == ("FLOAT", 1, 48000)
            actual = staged.read(dtype="float32", always_2d=True)
        np.testing.assert_array_equal(actual, selected / 32768)
        calls.append(semitones)
        return shutil.copyfile(source, target)

    monkeypatch.setattr(pitch_shift, "pitch_shift_wav", identity_render)
    right_up = audition(service, channel="right", reverse=True, pitch_semitones=3)
    right_down = audition(service, channel="right", reverse=True, pitch_semitones=-3)
    assert calls == [3, -3]
    assert right_up["previewPath"] != right_down["previewPath"]
    for result in (right_up, right_down):
        actual, _ = sf.read(result["previewPath"], dtype="int16", always_2d=True)
        np.testing.assert_array_equal(actual, expected_audition_samples(np.repeat(selected, 2, axis=1)))
    assert not list(proxy.parent.glob(".region-dsp-*"))


def test_transform_receipt_must_match_cached_audio_identity(region_case):
    service, _, metadata, _ = region_case
    _original_channels(metadata, 2)
    raw = audition(service)
    left = Path(audition(service, channel="left")["previewPath"])
    receipt = left.with_suffix(".json")
    payload = json.loads(receipt.read_text(encoding="utf8"))
    payload["transform"]["channel"] = "right"
    receipt.write_text(json.dumps(payload), encoding="utf8")

    with pytest.raises(ValueError, match="stale region preview"):
        audition(service, channel="left")
    assert not left.exists() and not receipt.exists()
    assert audition(service) == raw and Path(raw["previewPath"]).is_file()


def test_pitch_too_short_fails_closed_without_rendering(region_case, monkeypatch):
    service, proxy, _, _ = region_case
    monkeypatch.setattr(pitch_shift, "pitch_shift_wav", lambda *args: pytest.fail("Rendered a short pitch request"))
    with pytest.raises(ValueError, match="at least 100 ms"):
        audition(service, 0, 4799 / 48000, pitch_semitones=1)
    assert not list(proxy.parent.glob("*region*"))


@pytest.mark.parametrize("params", [
    {"pitch_semitones": True}, {"pitch_semitones": 12.1}, {"pitch_semitones": float("nan")},
    {"channel": "mono"}, {"channel": None}, {"active_threshold_dbfs": 1},
    {"active_threshold_dbfs": float("-inf")}, {"active_threshold_dbfs": False},
])
def test_transform_options_are_validated_without_writing_cache(region_case, params):
    service, proxy, _, _ = region_case
    with pytest.raises(ValueError):
        audition(service, **params)
    assert not list(proxy.parent.glob("region-*"))


@pytest.mark.parametrize("params", [{"channel": "left"}, {"pitch_semitones": 2}, {"active_threshold_dbfs": -50}])
def test_non_region_phase_rejects_transform_options_without_bounds(region_case, params):
    with pytest.raises(ValueError, match="region phase"):
        region_case[0].preview(1, phase="waveform", **params)


@pytest.mark.parametrize("warm", [False, True])
def test_cancelled_active_scan_leaves_no_new_cache_or_partial_files(region_case, monkeypatch, warm):
    service, proxy, _, _ = region_case
    cached = Path(audition(service)["previewPath"]) if warm else None
    context = RequestContext()

    def cancel_during_scan(path, **kwargs):
        assert Path(path).is_file()
        context.cancel()
        context.checkpoint()

    monkeypatch.setattr(region_preview, "detect_active_audio_ranges", cancel_during_scan)
    with request_context(context), pytest.raises(RequestCancelled):
        audition(service, active_threshold_dbfs=-40)
    assert not context.committed
    assert list(proxy.parent.glob("region-*.wav")) == ([cached] if warm else [])


def test_failed_pitch_cleans_private_staging_without_publishing(region_case, monkeypatch):
    service, proxy, _, _ = region_case
    before = set(proxy.parent.rglob("*"))

    def partial_failure(source, target, semitones):
        assert sf.info(source).subtype == "FLOAT"
        Path(target).write_bytes(b"partial")
        raise RuntimeError("synthetic DSP failure")

    monkeypatch.setattr(pitch_shift, "pitch_shift_wav", partial_failure)
    with pytest.raises(ValueError, match="synthetic DSP failure"):
        audition(service, pitch_semitones=5)
    assert set(proxy.parent.rglob("*")) == before

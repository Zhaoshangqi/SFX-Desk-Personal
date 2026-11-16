import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store


@pytest.mark.parametrize("channels", [1, 2, 4, 8])
def test_preview_peaks_preserve_each_full_resolution_source_channel(service, tmp_path, channels):
    source = tmp_path / "independent-channels.wav"
    samples = np.zeros((44099, channels), dtype=np.float32)
    for channel in range(channels):
        samples[100 + channel * 5000, channel] = (-1) ** channel * (channel + 1) / 10
    sf.write(source, samples, 44100, subtype="FLOAT")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    result = service.preview(file_id)
    assert result.get("channels") == channels
    assert result["sampleRate"] == 44100
    assert result["duration"] == 44099 / 44100
    assert sf.info(result["path"]).channels == 2
    assert sf.info(result["path"]).samplerate == 48000
    block_size = (len(samples) + 599) // 600
    expected = np.array([np.max(np.abs(samples[start:start + block_size]), axis=0)
                         for start in range(0, len(samples), block_size)]).T
    np.testing.assert_array_equal(result["channelPeaks"], expected)
    np.testing.assert_array_equal(result["peaks"], np.max(expected, axis=0))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("corruption", ["v2", "missing", "count", "ragged", "nan", "negative", "rate"])
def test_preview_rebuilds_legacy_or_invalid_channel_metadata(service, tmp_path, corruption):
    source = tmp_path / "cache-channels.wav"
    sf.write(source, np.tile([.1, -.2, .3, -.4], (4800, 1)), 96000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    expected = service.preview(file_id)
    metadata_path = Path(expected["path"]).with_suffix(".json")
    cached = json.loads(metadata_path.read_text(encoding="utf-8"))
    cached["result"].update(channels=4, sampleRate=96000, channelPeaks=[[.9] * len(expected["peaks"])] * 4)
    if corruption == "v2":
        cached["version"] = 2
    if corruption == "missing":
        del cached["result"]["channelPeaks"]
    if corruption == "count":
        cached["result"]["channels"] = 3
    if corruption == "ragged":
        cached["result"]["channelPeaks"][0] = [.1]
    if corruption == "nan":
        cached["result"]["channelPeaks"][0] = [float("nan")] * len(expected["peaks"])
    if corruption == "negative":
        cached["result"]["channelPeaks"][0] = [-.1] * len(expected["peaks"])
    if corruption == "rate":
        cached["result"]["sampleRate"] = 0
    metadata_path.write_text(json.dumps(cached), encoding="utf-8")
    result = service.preview(file_id)
    assert result.get("channels") == 4
    assert result["sampleRate"] == 96000
    np.testing.assert_allclose(np.max(result["channelPeaks"], axis=1), [.1, .2, .3, .4])
    assert json.loads(metadata_path.read_text(encoding="utf-8"))["version"] == 3


def test_preview_full_resolution_fallback_never_reads_downmixed_proxy(service, tmp_path, monkeypatch):
    source = tmp_path / "fallback-channels.wav"
    sf.write(source, np.tile([.1, -.2, .3, -.4], (4800, 1)), 96000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    original_open = sf.SoundFile

    def unsupported_source(path, *args, **kwargs):
        if Path(path) == source:
            raise RuntimeError("Source codec requires FFmpeg")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(sf, "SoundFile", unsupported_source)
    result = service.preview(file_id)
    assert result.get("channels") == 4
    assert result["sampleRate"] == 96000
    np.testing.assert_allclose(np.max(result["channelPeaks"], axis=1), [.1, .2, .3, .4])
    assert not list(Path(result["path"]).parent.glob("*.partial*"))


def test_many_channel_metadata_remains_a_decode_free_cache_hit(service, tmp_path, monkeypatch):
    source = tmp_path / "many-channels.wav"
    sf.write(source, np.random.default_rng(7).uniform(-.5, .5, (4800, 16)), 96000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    result = service.preview(file_id)
    assert result["channels"] == 16
    assert Path(result["path"]).with_suffix(".json").stat().st_size > 65536

    def forbidden_decode(*args, **kwargs):
        pytest.fail("Multichannel cache unexpectedly decoded audio")

    monkeypatch.setattr(sf, "SoundFile", forbidden_decode)
    assert service.preview(file_id) == result


def test_proxy_and_full_resolution_peaks_use_the_same_source_audio_stream(service, tmp_path):
    from sfx_model_kit.audio import resolve_ffmpeg

    first = tmp_path / "first.wav"
    second = tmp_path / "second.wav"
    source = tmp_path / "two-streams.mka"
    sf.write(first, np.full(9600, .1), 96000, subtype="FLOAT")
    sf.write(second, np.full((4800, 2), .8), 48000, subtype="FLOAT")
    subprocess.run([str(resolve_ffmpeg()), "-v", "error", "-nostdin", "-n", "-i", str(first), "-i", str(second),
                    "-map", "0:a:0", "-map", "1:a:0", "-disposition:a:0", "0", "-disposition:a:1", "default", "-c:a", "pcm_f32le", str(source)],
                   check=True, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    result = service.preview(file_id)
    assert result["channels"] == 1 and result["sampleRate"] == 96000
    np.testing.assert_allclose(result["channelPeaks"][0], .1)
    proxy, rate = sf.read(result["path"])
    assert rate == 48000 and .05 < np.max(np.abs(proxy)) < .2


def test_new_channel_cache_namespace_does_not_reuse_legacy_proxy(service, tmp_path):
    source = tmp_path / "legacy.wav"
    sf.write(source, np.full((4800, 4), .1), 96000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    first = service.preview(file_id)
    legacy_path = Path(first["path"]).with_name(first["sourceIdentity"] + ".wav")
    metadata_path = Path(first["path"]).with_suffix(".json")
    cached = json.loads(metadata_path.read_text(encoding="utf-8"))
    cached["version"] = 2
    cached["result"]["path"] = str(legacy_path)
    for field in ("channels", "sampleRate", "channelPeaks"):
        cached["result"].pop(field)
    Path(first["path"]).replace(legacy_path)
    metadata_path.unlink()
    legacy_path.with_suffix(".json").write_text(json.dumps(cached), encoding="utf-8")
    legacy_bytes = legacy_path.read_bytes()
    result = service.preview(file_id)
    assert result["path"] != str(legacy_path)
    assert result["channels"] == 4
    assert legacy_path.read_bytes() == legacy_bytes


@pytest.mark.parametrize("damage", ["truncated", "wrong-format"])
def test_preview_repairs_corrupt_cached_proxy_without_changing_source(service, tmp_path, damage):
    source = tmp_path / "cache-repair-source.wav"
    sf.write(source, np.full((4800, 4), .1), 96000, subtype="FLOAT")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    first = service.preview(file_id)
    proxy = Path(first["path"])
    if damage == "truncated":
        proxy.write_bytes(b"truncated owned QA proxy")
    else:
        sf.write(proxy, np.zeros(1600), 8000, subtype="PCM_16")
    result = service.preview(file_id)
    info = sf.info(result["path"])
    assert info.channels == 2 and info.samplerate == 48000 and info.frames == 2400
    assert result["channels"] == 4 and result["sampleRate"] == 96000
    assert result["sourceIdentity"] == first["sourceIdentity"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    assert not list(proxy.parent.glob("*.partial*"))


def test_preview_binds_waveform_to_source_and_caches_peaks(service, tmp_path, monkeypatch):
    source = tmp_path / "preview-source.wav"
    sf.write(source, np.ones((4800, 4), dtype=np.float32) * .1, 96000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    first = service.preview(file_id)
    assert first["fileId"] == file_id
    assert first["sourceIdentity"]
    monkeypatch.setattr(sf, "SoundFile", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Cached preview must not decode waveforms again")))
    assert service.preview(file_id) == first


def test_preview_selection_duration_uses_source_frames_not_resampled_rounding(service, tmp_path):
    source = tmp_path / "one-frame-short.wav"
    sf.write(source, np.zeros((44099, 1), dtype=np.float32), 44100, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    preview = service.preview(file_id)
    assert preview["duration"] == 44099 / 44100
    clip = service.prepare_clip(file_id=file_id, start=0, end=preview["duration"], source_identity=preview["sourceIdentity"])
    assert sf.info(clip["path"]).frames == 44099
    assert sf.info(clip["previewPath"]).channels == 2
    assert sf.info(clip["previewPath"]).samplerate == 48000


def test_clip_audition_contains_only_selected_source_audio(service, tmp_path):
    source = tmp_path / "bounded.wav"
    samples = np.concatenate([np.ones(48000), np.zeros(48000), -np.ones(48000)])
    sf.write(source, samples, 48000, subtype="FLOAT")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files LIMIT 1").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    preview = service.preview(file_id)
    clip = service.prepare_clip(file_id=file_id, start=1, end=2, source_identity=preview["sourceIdentity"])
    bounded, rate = sf.read(clip["previewPath"], always_2d=True)
    assert bounded.shape == (48000, 2) and rate == 48000
    assert np.count_nonzero(bounded) == 0

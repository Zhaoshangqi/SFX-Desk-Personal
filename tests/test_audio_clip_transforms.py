import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio_clips as clips
from sfx_model_kit.request_context import RequestCancelled, RequestContext, checkpoint, request_context


RATE = 48_000


def _case(tmp_path, samples, subtype="FLOAT"):
    source = tmp_path / "synthetic.wav"
    sf.write(source, samples, RATE, subtype=subtype)
    service = SimpleNamespace(data_root=tmp_path / "isolated profile", file_path=lambda _: source)
    return clips.AudioClips(service), source, service.data_root / "exports" / "clips"


def _prepare(backend, source, start, end, **options):
    return backend.prepare(7, start / RATE, end / RATE, clips.source_identity(source), **options)


def _force_ffmpeg(monkeypatch, source):
    original = sf.SoundFile

    def open_audio(path, *args, **kwargs):
        if Path(path) == source:
            raise RuntimeError("force FFmpeg decoder for synthetic input")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(sf, "SoundFile", open_audio)


def _assert_empty(root):
    assert not root.exists() or not list(root.iterdir())


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize(("channel", "index", "reverse"), [("left", 0, False), ("right", 1, True)])
def test_select_channel_is_exact_mono_across_block_boundary(tmp_path, monkeypatch, fallback, channel, index, reverse):
    samples = np.random.default_rng(42).uniform(-.8, .8, (100_000, 2)).astype("float32")
    samples[4_000:17_000, index] = 0
    backend, source, _ = _case(tmp_path, samples)
    before = source.read_bytes()
    if fallback:
        _force_ffmpeg(monkeypatch, source)
    result = _prepare(backend, source, 11.2, 92_455.3, reverse=reverse, channel=channel)

    path = Path(result["path"])
    actual, rate = sf.read(path, dtype="float32", always_2d=True)
    expected = samples[11:92_455, index:index + 1]
    np.testing.assert_array_equal(actual, expected[::-1] if reverse else expected)
    assert rate == RATE and result["channels"] == 1
    assert (result["startFrame"], result["endFrame"]) == (11, 92_455)
    assert result["channel"] == channel and bool(result.get("reversed")) is reverse
    assert path.name == f"synthetic__{'reverse' if reverse else 'clip'}__{channel}.wav"
    assert "pitchSemitones" not in result and "peakGain" not in result
    assert source.read_bytes() == before


@pytest.mark.parametrize("compressed", [False, True])
def test_combined_reverse_pitch_and_channel_keeps_crop_duration_and_silence(tmp_path, compressed):
    time = np.arange(126_457) / RATE
    left = .4 * np.sin(2 * np.pi * 910 * time)
    right = .35 * np.sin(2 * np.pi * 350 * time) * ((time >= 1.36) & (time < 2.0))
    backend, source, _ = _case(tmp_path, np.column_stack((left, right)), subtype="PCM_24")
    if compressed:
        alac = source.with_suffix(".m4a")
        subprocess.run(
            [str(clips.resolve_ffmpeg()), "-v", "error", "-nostdin", "-n", "-i", str(source), "-c:a", "alac", str(alac)],
            check=True, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with pytest.raises(RuntimeError):
            sf.info(alac)
        source = alac
        backend.service.file_path = lambda _: alac
    original = source.read_bytes(), source.stat().st_mtime_ns
    start, end = 9_601, 115_203
    result = _prepare(backend, source, start, end, reverse=True, pitch_semitones=12, channel="right")

    path = Path(result["path"])
    with sf.SoundFile(path) as audio:
        assert (audio.frames, audio.samplerate, audio.channels, audio.subtype) == (end - start, RATE, 1, "FLOAT")
        samples = audio.read(dtype="float32")
    strongest = samples[26_400:43_200]
    spectrum = np.abs(np.fft.rfft(strongest * np.hanning(len(strongest))))
    assert np.argmax(spectrum) * RATE / len(strongest) == pytest.approx(700, abs=4)
    assert np.std(strongest) > .19
    assert np.max(np.abs(samples[:9_600])) < 1e-6
    assert np.max(np.abs(samples[62_400:])) < 1e-6
    assert result["duration"] == (end - start) / RATE
    assert (result["startFrame"], result["endFrame"]) == (start, end)
    assert (result["pitchSemitones"], result["channel"], result["reversed"]) == (12, "right", True)
    assert path.name == "synthetic__reverse__pitch+12st__right.wav"
    manifest = json.loads((path.parent / "artifact.json").read_text(encoding="utf-8"))
    assert all(manifest[key] == value for key, value in result.items())
    assert manifest["bytes"] == path.stat().st_size
    assert set(path.parent.iterdir()) == {path, path.parent / "artifact.json"}
    assert (source.read_bytes(), source.stat().st_mtime_ns) == original


def test_fractional_pitch_preserves_stereo_and_attenuates_overload_without_flattening(tmp_path):
    time = np.arange(RATE) / RATE
    wave = np.sin(2 * np.pi * 420 * time)
    backend, source, _ = _case(tmp_path, np.column_stack((1.5 * wave, .375 * wave)))
    result = _prepare(backend, source, 0, RATE, pitch_semitones=-6.5)

    path = Path(result["path"])
    samples, rate = sf.read(path, dtype="float32", always_2d=True)
    assert samples.shape == (RATE, 2) and result["channels"] == 2 and rate == RATE
    assert np.max(np.abs(samples)) <= 1.0
    assert np.max(np.abs(samples)) >= .99
    assert np.count_nonzero(np.abs(samples[:, 0]) > .99) < .15 * RATE
    np.testing.assert_allclose(samples[:, 1], .25 * samples[:, 0], atol=1e-6)
    spectrum = np.abs(np.fft.rfft(samples[:, 0] * np.hanning(RATE)))
    assert np.argmax(spectrum) == pytest.approx(288.5, abs=2)
    assert .5 < result["peakGain"] < .8 and result["pitchSemitones"] == -6.5
    assert "channel" not in result
    assert json.loads((path.parent / "artifact.json").read_text(encoding="utf-8"))["peakGain"] == result["peakGain"]


def test_channel_peak_gain_ignores_discarded_channel_and_scales_only_when_needed(tmp_path):
    samples = np.tile(np.array([[0.25, -4.0], [0.5, 8.0]], dtype="float32"), (12, 1))
    backend, source, _ = _case(tmp_path, samples)
    left = _prepare(backend, source, 0, len(samples), channel="left")
    right = _prepare(backend, source, 0, len(samples), channel="right")
    np.testing.assert_array_equal(sf.read(left["path"], dtype="float32")[0], samples[:, 0])
    np.testing.assert_allclose(sf.read(right["path"], dtype="float32")[0], samples[:, 1] / 8, atol=1e-7)
    assert "peakGain" not in left
    assert right["peakGain"] == pytest.approx(.125)


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("source_channels", [1, 3])
def test_channel_selection_requires_exactly_two_source_channels(tmp_path, monkeypatch, fallback, source_channels):
    backend, source, root = _case(tmp_path, np.zeros((RATE, source_channels)))
    if fallback:
        _force_ffmpeg(monkeypatch, source)
    with pytest.raises(ValueError, match="exactly two"):
        _prepare(backend, source, 0, RATE, channel="left")
    _assert_empty(root)


@pytest.mark.parametrize("options", [
    {"channel": "Left"}, {"channel": None}, {"channel": True},
    {"pitch_semitones": -12.01}, {"pitch_semitones": 12.01}, {"pitch_semitones": "12"},
    {"pitch_semitones": True}, {"pitch_semitones": float("nan")}, {"pitch_semitones": float("inf")},
])
def test_invalid_transform_controls_fail_before_source_lookup(tmp_path, options):
    def forbidden(_):
        pytest.fail("Invalid transform touched the source")

    backend = clips.AudioClips(SimpleNamespace(data_root=tmp_path, file_path=forbidden))
    with pytest.raises(ValueError, match="pitch_semitones|channel"):
        backend.prepare(7, 0, 1, "synthetic", **options)
    assert not list(tmp_path.iterdir())


def test_explicit_defaults_keep_the_legacy_artifact_shape_and_samples(tmp_path):
    samples = np.full((60, 2), 1.5, dtype="float32")
    backend, source, _ = _case(tmp_path, samples)
    legacy = _prepare(backend, source, 0, 60, reverse=True)
    defaults = _prepare(backend, source, 0, 60, reverse=True, pitch_semitones=0, channel="all")
    assert {k: v for k, v in legacy.items() if k not in ("token", "path")} == {
        k: v for k, v in defaults.items() if k not in ("token", "path")
    }
    assert Path(defaults["path"]).name == Path(legacy["path"]).name == "synthetic__reverse.wav"
    # libsndfile stamps each float WAV's PEAK chunk with the write time.
    for result in (legacy, defaults):
        info = sf.info(result["path"])
        assert (info.format, info.subtype, info.samplerate, info.channels, info.frames) == ("WAV", "FLOAT", RATE, 2, 60)
        np.testing.assert_array_equal(sf.read(result["path"], dtype="float32")[0], samples)


def test_missing_pitch_backend_cleans_selection_and_does_not_publish(tmp_path, monkeypatch):
    backend, source, root = _case(tmp_path, np.zeros((RATE, 2)))
    monkeypatch.setattr(clips, "resolve_ffmpeg", lambda: None)
    with pytest.raises(FileNotFoundError, match="FFmpeg"):
        _prepare(backend, source, 0, RATE, pitch_semitones=-12, channel="right")
    _assert_empty(root)


def test_cancellation_cleans_current_transform_without_touching_prior_clip(tmp_path, monkeypatch):
    backend, source, root = _case(tmp_path, np.zeros((RATE, 2)))
    prior = Path(_prepare(backend, source, 0, RATE)["path"])
    context = RequestContext()
    before = prior.read_bytes()

    def interrupted(_source, target, _semitones, **kwargs):
        target.write_bytes(b"partial transform")
        context.cancel()
        checkpoint()

    monkeypatch.setattr(clips, "pitch_shift_wav", interrupted, raising=False)
    with request_context(context), pytest.raises(RequestCancelled):
        _prepare(backend, source, 0, RATE, pitch_semitones=-12)
    assert list(root.iterdir()) == [prior.parent]
    assert prior.read_bytes() == before and (prior.parent / "artifact.json").is_file()

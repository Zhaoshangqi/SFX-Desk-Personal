import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio_clips, desktop_service
from test_region_preview import expected_audition_samples


@pytest.fixture
def selection_case(tmp_path, monkeypatch):
    assert tmp_path.drive.upper() == "E:"
    service = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    service.data_root = tmp_path / "profile"
    source = tmp_path / "original.wav"
    sf.write(source, np.tile([23900, -11950], (192000, 1)).astype(np.int16), 48000, subtype="PCM_16")
    service.file_path = lambda file_id: source
    state = {"conversions": [], "reads": [], "writes": []}
    original_prepare = audio_clips.AudioClips.prepare
    original_run = desktop_service.subprocess.run
    original_read = sf.SoundFile.read
    original_write = sf.SoundFile.write

    def record_prepare(clips, **params):
        state["source_before"] = source.read_bytes()
        result = original_prepare(clips, **params)
        state["prepared"] = result.copy()
        state["export_before"] = Path(result["path"]).read_bytes()
        state["manifest"] = Path(result["path"]).parent / "artifact.json"
        state["manifest_before"] = state["manifest"].read_bytes()
        return result

    def convert(command, **kwargs):
        assert command[command.index("-i") + 1] == state["prepared"]["path"]
        state["conversions"].append(command)
        result = original_run(command, **kwargs)
        temporary = Path(command[-1])
        assert temporary.is_relative_to(service.data_root / "cache/previews")
        state["hard_cut"] = tmp_path / "hard-cut-preview.wav"
        state["hard_cut"].write_bytes(temporary.read_bytes())
        with sf.SoundFile(temporary) as audio:
            state["raw"] = original_read(audio, dtype="int16", always_2d=True)
        if "mutate" in state:
            state["mutate"](temporary)
        return result

    def is_preview(audio):
        name = Path(audio.name).name
        return name.startswith("clip-") and name.endswith(".partial.wav")

    def tracked_read(audio, frames=-1, *args, **kwargs):
        if is_preview(audio):
            state["reads"].append((audio.tell(), frames))
        return original_read(audio, frames, *args, **kwargs)

    def tracked_write(audio, data):
        if is_preview(audio):
            state["writes"].append((audio.tell(), len(data)))
        return original_write(audio, data)

    def forbidden(*args, **kwargs):
        pytest.fail("Fallback audition waited for or generated a full proxy")

    monkeypatch.setattr(audio_clips.AudioClips, "prepare", record_prepare)
    monkeypatch.setattr(desktop_service.subprocess, "run", convert)
    monkeypatch.setattr(sf.SoundFile, "read", tracked_read)
    monkeypatch.setattr(sf.SoundFile, "write", tracked_write)
    monkeypatch.setattr(service, "preview", forbidden)
    monkeypatch.setattr(service, "_preview", forbidden)

    def prepare(start_frame=6000, frames=126000, reverse=False):
        rate = sf.info(source).samplerate
        return service.prepare_clip(file_id=1, start=start_frame / rate,
                                    end=(start_frame + frames) / rate,
                                    source_identity=audio_clips.source_identity(source), reverse=reverse)

    yield SimpleNamespace(service=service, source=source, state=state, prepare=prepare, is_preview=is_preview)
    if "prepared" in state:
        assert source.read_bytes() == state["source_before"]
        assert Path(state["prepared"]["path"]).read_bytes() == state["export_before"]
        assert state["manifest"].read_bytes() == state["manifest_before"]
    assert not list(tmp_path.rglob("*.partial*"))


def test_reverse_selection_uses_the_same_reversed_artifact_for_daw_and_proxy(selection_case):
    case = selection_case
    samples = np.random.default_rng(21).integers(-18000, 18000, size=(100000, 2), dtype=np.int16)
    sf.write(case.source, samples, 48000, subtype="PCM_16")
    start, frames = 1517, 75019
    result = case.prepare(start_frame=start, frames=frames, reverse=True)
    expected = samples[start:start + frames][::-1]
    assert result["reversed"] is True
    manifest = json.loads(case.state["manifest_before"])
    assert manifest["token"] == result["token"]
    assert manifest["fileName"] == Path(result["path"]).name
    exported, rate = sf.read(result["path"], dtype="float32", always_2d=True)
    assert rate == 48000
    np.testing.assert_array_equal(exported, expected.astype(np.float32) / 32768)
    proxy, proxy_rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert proxy_rate == 48000
    np.testing.assert_array_equal(proxy, expected_audition_samples(expected))


def test_fallback_selection_natural_end_is_zero_without_changing_durable_clip(selection_case):
    case = selection_case
    assert not (case.service.data_root / "cache/previews").exists()
    result = case.prepare()
    actual, rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    raw = case.state["raw"]
    np.testing.assert_array_equal(raw[[0, -1]], [[23900, -11950], [23900, -11950]])
    np.testing.assert_array_equal(actual[[0, -1]], np.zeros((2, 2), dtype=np.int16))
    assert actual.shape == raw.shape == (126000, 2) and rate == 48000
    np.testing.assert_array_equal(actual, expected_audition_samples(raw))
    np.testing.assert_array_equal(actual[240:-240], raw[240:-240])
    steps = np.abs(np.diff(np.pad(actual.astype(np.int32), ((1, 1), (0, 0))), axis=0))
    assert steps.max(axis=0).tolist() == [100, 50]
    assert result == {**case.state["prepared"], "previewPath": result["previewPath"]}
    assert Path(result["previewPath"]) == case.service.data_root / "cache/previews" / f"clip-{result['token']}.wav"
    exported, _ = sf.read(result["path"], dtype="float32", always_2d=True)
    np.testing.assert_array_equal(exported, raw.astype(np.float32) / 32768)
    assert json.loads(case.state["manifest_before"])["token"] == result["token"]


@pytest.mark.parametrize("frames", [1, 2, 3, 4, 5, 239, 240, 241, 478, 479, 480, 481, 1001, 126000])
def test_fallback_fade_edits_only_bounded_edges_without_another_decode(selection_case, frames):
    case = selection_case
    result = case.prepare(frames=frames)
    actual, rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert actual.shape == (frames, 2) and rate == 48000
    np.testing.assert_array_equal(actual, expected_audition_samples(case.state["raw"]))
    np.testing.assert_array_equal(actual, actual[::-1])
    assert len(case.state["conversions"]) == 1
    assert case.state["reads"] == case.state["writes"]
    assert sum(count for offset, count in case.state["reads"]) == min(frames, 480)
    assert all(0 < count <= 240 for offset, count in case.state["reads"])


@pytest.mark.parametrize("rate,channels,subtype", [(96000, 6, "FLOAT"), (44100, 1, "PCM_24"), (192000, 2, "FLOAT")])
def test_fallback_fade_preserves_original_export_frames_rate_and_channels(selection_case, rate, channels, subtype):
    case = selection_case
    samples = np.random.default_rng(19).uniform(-.5, .5, (96000, channels)).astype(np.float32)
    sf.write(case.source, samples, rate, subtype=subtype)
    original, _ = sf.read(case.source, dtype="float32", always_2d=True)
    result = case.prepare(start_frame=1235, frames=71111)
    exported, export_rate = sf.read(result["path"], dtype="float32", always_2d=True)
    assert export_rate == result["sampleRate"] == rate
    assert result["channels"] == channels
    assert (result["startFrame"], result["endFrame"]) == (1235, 72346)
    np.testing.assert_array_equal(exported, original[1235:72346])
    preview, preview_rate = sf.read(result["previewPath"], dtype="int16", always_2d=True)
    assert preview_rate == 48000 and preview.shape == case.state["raw"].shape
    np.testing.assert_array_equal(preview, expected_audition_samples(case.state["raw"]))


@pytest.mark.parametrize("fault", ["empty", "duration", "mono", "rate", "float"])
def test_invalid_fallback_preview_fails_before_edge_edits_and_keeps_export(selection_case, fault):
    case = selection_case

    def mutate(path):
        raw = case.state["raw"]
        data = {"empty": raw[:0], "duration": raw[:-8], "mono": raw[:, :1]}.get(fault, raw)
        sf.write(path, data, 44100 if fault == "rate" else 48000,
                 subtype="FLOAT" if fault == "float" else "PCM_16")
        case.state["writes"].clear()

    case.state["mutate"] = mutate
    with pytest.raises(ValueError):
        case.prepare()
    assert not case.state["reads"] and not case.state["writes"]
    assert not list((case.service.data_root / "cache/previews").glob("clip-*.wav"))


@pytest.mark.parametrize("fault", ["short_read", "write", "publish"])
def test_failed_fallback_edge_processing_cleans_preview_not_durable_export(selection_case, monkeypatch, fault):
    case = selection_case
    original_read = sf.SoundFile.read
    original_write = sf.SoundFile.write
    original_replace = Path.replace

    def read(audio, *args, **kwargs):
        block = original_read(audio, *args, **kwargs)
        return block[:0] if case.is_preview(audio) else block

    def write(audio, data):
        if case.is_preview(audio):
            raise OSError("injected preview edge write failure")
        return original_write(audio, data)

    def replace(path, target):
        if path.name.startswith("clip-"):
            raise OSError("injected preview publish failure")
        return original_replace(path, target)

    if fault == "short_read":
        monkeypatch.setattr(sf.SoundFile, "read", read)
    elif fault == "write":
        monkeypatch.setattr(sf.SoundFile, "write", write)
    else:
        monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(ValueError if fault == "short_read" else OSError):
        case.prepare()
    assert not list((case.service.data_root / "cache/previews").glob("clip-*.wav"))

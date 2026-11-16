import sys

import pytest

from sfx_model_kit import audio


@pytest.fixture
def decoder_candidates(tmp_path, monkeypatch):
    assert tmp_path.drive.lower() == "e:"
    project_root = tmp_path / "developer project 开发"
    model_root = tmp_path / "poisoned models"
    candidates = [
        tmp_path / "poisoned override" / "ffmpeg.exe",
        tmp_path / "poisoned PATH" / "ffmpeg.exe",
        model_root / "tools" / "ffmpeg" / "ffmpeg.exe",
        project_root / "models" / "tools" / "ffmpeg" / "ffmpeg.exe",
    ]
    for candidate in candidates:
        candidate.parent.mkdir(parents=True)
        candidate.touch()
    monkeypatch.setattr(
        audio, "__file__", str(project_root / "src" / "sfx_model_kit" / "audio.py")
    )
    monkeypatch.setenv("SFX_FFMPEG", str(candidates[0]))
    monkeypatch.setenv("PATH", str(candidates[1].parent))
    monkeypatch.setenv("PATHEXT", ".EXE")
    monkeypatch.setenv("SFX_MODEL_ROOT", str(model_root))
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.chdir(tmp_path)
    return candidates


@pytest.fixture
def frozen_decoder(decoder_candidates, tmp_path, monkeypatch):
    resources = tmp_path / "独立 发行包" / "resources"
    internal = resources / "worker" / "_internal"
    internal.mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "unrelated python.exe"))
    return resources / "models" / "tools" / "ffmpeg" / "ffmpeg.exe"


def test_frozen_prefers_bundled_decoder_over_poisoned_environment(frozen_decoder):
    frozen_decoder.parent.mkdir(parents=True)
    frozen_decoder.touch()

    assert audio.resolve_ffmpeg() == frozen_decoder.resolve()


@pytest.mark.parametrize("missing_candidates", range(4), ids=["env", "path", "models", "project"])
def test_frozen_missing_decoder_never_falls_back(
    frozen_decoder, decoder_candidates, missing_candidates
):
    for candidate in decoder_candidates[:missing_candidates]:
        candidate.unlink()

    assert audio.resolve_ffmpeg() is None


def test_frozen_rejects_directory_in_place_of_bundled_decoder(frozen_decoder):
    frozen_decoder.mkdir(parents=True)

    assert audio.resolve_ffmpeg() is None


@pytest.mark.parametrize("bundled", [False, True])
def test_frozen_does_not_probe_path(frozen_decoder, monkeypatch, bundled):
    if bundled:
        frozen_decoder.parent.mkdir(parents=True)
        frozen_decoder.touch()

    def forbidden_lookup(*args, **kwargs):
        pytest.fail("Frozen decoder resolution must not inspect PATH")

    monkeypatch.setattr(audio.shutil, "which", forbidden_lookup)

    assert audio.resolve_ffmpeg() == (frozen_decoder.resolve() if bundled else None)


@pytest.mark.parametrize("runtime_root", [None, ""])
def test_frozen_missing_runtime_root_returns_none(
    frozen_decoder, monkeypatch, runtime_root
):
    if runtime_root is None:
        monkeypatch.delattr(sys, "_MEIPASS")
    else:
        monkeypatch.setattr(sys, "_MEIPASS", runtime_root)

    assert audio.resolve_ffmpeg() is None


def test_frozen_missing_decoder_preserves_explicit_decode_error(
    frozen_decoder, tmp_path, monkeypatch
):
    source = tmp_path / "unsupported audio.wav"
    source.write_bytes(b"not a supported audio format")

    def forbidden_process(*args, **kwargs):
        pytest.fail("Missing bundled decoder must not launch an external process")

    monkeypatch.setattr(audio.subprocess, "run", forbidden_process)

    with pytest.raises(RuntimeError, match="FFmpeg was not found"):
        audio.load_audio_mono(source)


@pytest.mark.parametrize("frozen_flag", [None, False], ids=["absent", "false"])
@pytest.mark.parametrize(
    "missing_candidates", range(5), ids=["env", "path", "models", "project", "none"]
)
def test_nonfrozen_preserves_decoder_resolution_order(
    decoder_candidates, tmp_path, monkeypatch, frozen_flag, missing_candidates
):
    if frozen_flag is not None:
        monkeypatch.setattr(sys, "frozen", frozen_flag, raising=False)
    internal = tmp_path / "ignored package" / "resources" / "worker" / "_internal"
    internal.mkdir(parents=True)
    bundled = internal.parent.parent / "models" / "tools" / "ffmpeg" / "ffmpeg.exe"
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    for candidate in decoder_candidates[:missing_candidates]:
        candidate.unlink()
    expected = (
        decoder_candidates[missing_candidates].resolve()
        if missing_candidates < len(decoder_candidates)
        else None
    )

    assert audio.resolve_ffmpeg() == expected


def test_nonfrozen_unset_overrides_preserve_project_fallback(
    decoder_candidates, monkeypatch
):
    monkeypatch.delenv("SFX_FFMPEG")
    monkeypatch.delenv("SFX_MODEL_ROOT")
    monkeypatch.setenv("PATH", "")

    assert audio.resolve_ffmpeg() == decoder_candidates[-1].resolve()

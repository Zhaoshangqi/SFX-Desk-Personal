import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import preview_cancellation, waveform_preview
from sfx_model_kit.audio_clips import source_identity
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_preview_staging import preview_case


def expected_peaks(samples):
    bin_size = max(1, (len(samples) + 599) // 600)
    peaks = [float(np.max(np.abs(samples[start:start + bin_size])))
             for start in range(0, len(samples), bin_size)]
    count = min(96, len(peaks))
    return [max(peaks[index * len(peaks) // count:(index + 1) * len(peaks) // count])
            for index in range(count)]


def forbid(*args, **kwargs):
    pytest.fail("Thumbnail attempted model work, proxy conversion, or unexpected decoding")


def test_thumbnail_returns_real_transient_maxima_without_proxy_or_models(preview_case, monkeypatch):
    service, source, samples = preview_case
    monkeypatch.setattr(service, "models", forbid)
    monkeypatch.setattr(service, "_preview", forbid)
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", forbid)
    result = service.waveform_thumbnail(1)
    assert result == {"fileId": 1, "sourceIdentity": source_identity(source),
                      "peaks": expected_peaks(samples), "duration": len(samples) / 44100,
                      "sampleRate": 44100, "channels": 4}
    assert len(result["peaks"]) == 96
    assert max(result["peaks"]) == float(np.max(np.abs(samples)))
    assert not list(service.data_root.rglob("*.wav"))


@pytest.mark.parametrize("frames", [1, 95, 96, 97, 599, 600, 601, 1201])
def test_thumbnail_size_bounds_preserve_maxima(tmp_path, monkeypatch, frames):
    service = DesktopService.__new__(DesktopService)
    service.data_root = tmp_path / "profile"
    source = tmp_path / "bounded.wav"
    samples = np.zeros((frames, 2), dtype=np.float32)
    samples[-1, 1] = -0.875
    sf.write(source, samples, 48000, subtype="FLOAT")
    monkeypatch.setattr(service, "file_path", lambda file_id: source)
    result = service.waveform_thumbnail(1)
    assert 1 <= len(result["peaks"]) <= 96
    assert result["peaks"] == expected_peaks(samples)
    assert result["peaks"][-1] == 0.875


@pytest.mark.parametrize("cache_kind", ["waveform", "complete"])
def test_thumbnail_reuses_existing_valid_disk_cache_without_decode(preview_case, monkeypatch, cache_kind):
    service, source, samples = preview_case
    waveform = service.preview(1, phase="waveform")
    if cache_kind == "complete":
        directory = service.data_root / "cache/previews"
        identity = waveform["sourceIdentity"]
        destination = directory / (identity + ".v3.wav")
        sf.write(destination, samples[:, :2], 44100, subtype="FLOAT")
        stat = destination.stat()
        (directory / (identity + ".v3.json")).write_text(json.dumps({
            "version": 3, "bytes": stat.st_size, "modifiedNs": stat.st_mtime_ns,
            "result": {**waveform, "path": str(destination)}}), encoding="utf8")
        (directory / (identity + ".wave-v1.json")).unlink()
    monkeypatch.setattr(sf, "SoundFile", forbid)
    monkeypatch.setattr(service, "_preview", forbid)
    assert service.waveform_thumbnail(1)["peaks"] == expected_peaks(samples)


@pytest.mark.parametrize("file_id", [None, True, False, "1", 1.0, 0, -1, 2**53, [], {}])
def test_thumbnail_rejects_invalid_ids_before_source_access(preview_case, monkeypatch, file_id):
    service = preview_case[0]
    monkeypatch.setattr(service, "file_path", forbid)
    with pytest.raises(ValueError, match="file_id"):
        service.waveform_thumbnail(file_id)


def test_thumbnail_dispatch_and_unknown_id_use_catalog_without_model_work(tmp_path, monkeypatch):
    directory = tmp_path / "profile"
    directory.mkdir()
    schema = Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
    with sqlite3.connect(directory / "app.sqlite3") as connection:
        connection.executescript(schema.read_text())
    service = DesktopService(tmp_path / "profile", tmp_path / "no-models")
    monkeypatch.setattr(service, "models", forbid)
    try:
        with pytest.raises(ValueError, match="Audio file no longer exists"):
            service.dispatch("waveform_thumbnail", {"file_id": 1})
        source = tmp_path / "source.wav"
        samples = np.ones((32, 1), dtype=np.float32) * 0.25
        sf.write(source, samples, 48000, subtype="FLOAT")
        monkeypatch.setattr(service, "file_path", lambda file_id: source)
        assert service.dispatch("waveform_thumbnail", {"file_id": 1})["peaks"] == [0.25] * 32
    finally:
        service.close()


@pytest.mark.parametrize("warm", [False, True])
def test_thumbnail_source_change_rejects_before_commit(preview_case, monkeypatch, warm):
    service, source, samples = preview_case
    if warm:
        service.preview(1, phase="waveform")
    before = {path: path.read_bytes() for path in service.data_root.rglob("*") if path.is_file()}
    identity = source_identity(source)
    identities = iter([identity, "changed"])
    monkeypatch.setattr(waveform_preview, "source_identity", lambda path: next(identities))
    context = RequestContext()
    with request_context(context), pytest.raises(ValueError, match="Source changed|源文件"):
        service.waveform_thumbnail(1)
    assert not context.committed
    assert {path: path.read_bytes() for path in service.data_root.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("cancel_at", ["read", "publish"])
def test_thumbnail_cancellation_never_publishes_partial_cache(preview_case, monkeypatch, cancel_at):
    service = preview_case[0]
    context = RequestContext()
    if cancel_at == "read":
        original = sf.SoundFile.blocks

        def blocks(audio, *args, **kwargs):
            for block in original(audio, *args, **kwargs):
                context.cancel()
                yield block

        monkeypatch.setattr(sf.SoundFile, "blocks", blocks)
    else:
        original = waveform_preview.json.dumps

        def dumps(*args, **kwargs):
            result = original(*args, **kwargs)
            context.cancel()
            return result

        monkeypatch.setattr(waveform_preview.json, "dumps", dumps)
    with request_context(context), pytest.raises(RequestCancelled):
        service.waveform_thumbnail(1)
    assert not context.committed
    assert not list(service.data_root.rglob("*.json"))


def test_thumbnail_unsupported_codec_rejects_without_ffmpeg(preview_case, monkeypatch):
    service = preview_case[0]

    def unsupported(*args, **kwargs):
        raise RuntimeError("unsupported codec")

    monkeypatch.setattr(sf, "SoundFile", unsupported)
    monkeypatch.setattr(service, "_preview", forbid)
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", forbid)
    with pytest.raises(ValueError, match="Unsupported.*thumbnail|thumbnail.*unsupported"):
        service.waveform_thumbnail(1)
    assert not list(service.data_root.rglob("*.json"))
    assert not list(service.data_root.rglob("*.wav"))


def test_thumbnail_ignores_preview_lock_and_concurrent_staging_is_unique(preview_case, monkeypatch):
    service = preview_case[0]
    barrier = threading.Barrier(2)
    original = waveform_preview.extract_waveform
    paths = []
    original_open = Path.open

    def extract(audio):
        barrier.wait(timeout=3)
        return original(audio)

    def record_open(path, *args, **kwargs):
        if args and args[0] == "xb":
            paths.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(waveform_preview, "extract_waveform", extract)
    monkeypatch.setattr(Path, "open", record_open)
    with ThreadPoolExecutor(max_workers=2) as executor:
        service.preview_lock.acquire()
        try:
            futures = [executor.submit(service.waveform_thumbnail, 1) for index in range(2)]
            results = [future.result(timeout=4) for future in futures]
        finally:
            service.preview_lock.release()
    assert results[0] == results[1]
    assert len(paths) == len(set(paths)) == 2
    assert not list(service.data_root.rglob("*.partial*"))
    assert len(list(service.data_root.rglob("*.wave-v1.json"))) == 1


def test_thumbnail_reuses_valid_winning_cache_when_windows_denies_concurrent_replace(preview_case, monkeypatch):
    service = preview_case[0]
    original_replace = Path.replace

    def competing_replace(path, destination):
        original_replace(path, destination)
        raise PermissionError("Windows concurrent cache publication")

    monkeypatch.setattr(Path, "replace", competing_replace)
    result = service.waveform_thumbnail(1)
    assert result["fileId"] == 1
    assert len(result["peaks"]) == 96
    assert not list(service.data_root.rglob("*.partial*"))


def test_thumbnail_does_not_hide_permission_error_without_valid_winning_cache(preview_case, monkeypatch):
    service = preview_case[0]

    def denied_replace(path, destination):
        destination.write_text("{}", encoding="utf8")
        raise PermissionError("Read only cache")

    monkeypatch.setattr(Path, "replace", denied_replace)
    with pytest.raises(PermissionError, match="Read only cache"):
        service.waveform_thumbnail(1)
    assert not list(service.data_root.rglob("*.partial*"))

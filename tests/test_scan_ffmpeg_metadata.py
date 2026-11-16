import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit import audio, embedded_metadata, scan_metadata
from sfx_model_kit.desktop_store import connect
from test_index_progress import fixture, run_scan


@pytest.fixture
def ffmpeg():
    executable = audio.resolve_ffmpeg()
    if executable is None:
        pytest.skip("FFmpeg not installed")
    return executable


def synthetic(tmp_path, ffmpeg, suffix, options=()):
    path = tmp_path / ("synthetic" + suffix)
    subprocess.run([str(ffmpeg), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                    "sine=frequency=997:sample_rate=44100:duration=0.25", "-ac", "2",
                    "-metadata", "comment=metal door", "-metadata", "album=Test library",
                    *options, str(path)], check=True, capture_output=True, timeout=15)
    return path


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "test.sqlite3"
    package = Path(scan_metadata.__file__).parent
    with sqlite3.connect(path) as connection:
        connection.executescript((package / "desktop_initial_schema.sql").read_text())
        connection.executescript((package / "desktop_schema.sql").read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'ready','now','now')", (str(tmp_path),))
    return path


def prepare(database, path):
    return scan_metadata.prepare_file(database, "test", path, embedded_metadata.extract_metadata, lambda: None)


def test_real_aac_technical_metadata_and_receipt_reuse(tmp_path, ffmpeg, database, monkeypatch):
    path = synthetic(tmp_path, ffmpeg, ".aac", ("-c:a", "aac"))
    original = path.read_bytes()
    first = prepare(database, path)
    assert first["technical"]["sample_rate"] == 44100
    assert first["technical"]["channels"] == 2
    assert 250 <= first["technical"]["duration_ms"] <= 330
    with connect(database) as connection:
        scan_metadata.persist_file(connection, "test", first)
    monkeypatch.setattr(scan_metadata.sf, "info", lambda *args: pytest.fail("complete receipt must reuse"))
    second = prepare(database, path)
    assert second["reused"]
    assert path.read_bytes() == original


def test_missing_technical_fields_prevent_receipt_reuse(tmp_path, ffmpeg, database):
    path = synthetic(tmp_path, ffmpeg, ".aac", ("-c:a", "aac"))
    first = prepare(database, path)
    with connect(database) as connection:
        scan_metadata.persist_file(connection, "test", first)
        connection.execute("UPDATE audio_details SET sample_rate=NULL,channels=NULL,duration_ms=NULL")
    second = prepare(database, path)
    assert not second["reused"]
    assert second["technical"]["sample_rate"] == 44100


@pytest.mark.parametrize("suffix,options", [(".ogg", ("-c:a", "libvorbis")), (".wav", ("-rf64", "always")), (".m4a", ("-c:a", "aac"))])
def test_real_fallback_embedded_tags(tmp_path, ffmpeg, suffix, options):
    path = synthetic(tmp_path, ffmpeg, suffix, options)
    original = path.read_bytes()
    result = embedded_metadata.extract_metadata(path)
    assert result["state"] == "extracted"
    assert result["fields"]["description"] == "metal door"
    assert result["fields"]["collection"] == "Test library"
    assert result["provenance"]["description"].startswith("FFmpeg:")
    assert path.read_bytes() == original


def test_aac_decode_equals_original_ffmpeg_pipeline(tmp_path, ffmpeg):
    path = synthetic(tmp_path, ffmpeg, ".aac", ("-c:a", "aac"))
    expected = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "1", "-ar", "48000", "-"], capture_output=True, check=True, timeout=15)
    actual, rate = audio.load_audio_mono(path)
    np.testing.assert_array_equal(actual, np.frombuffer(expected.stdout, dtype="<f4"))
    assert rate == 48000


def test_unknown_format_stays_unsupported(tmp_path):
    path = tmp_path / "unknown.bin"
    path.write_bytes(b"unknown format")
    assert embedded_metadata.extract_metadata(path)["state"] == "unsupported"


def test_scan_preserves_one_shot_cancellation(tmp_path, database):
    path = tmp_path / "synthetic.aac"
    path.write_bytes(b"synthetic")
    cancellation = RuntimeError("cancel metadata")
    checks = 0

    def check():
        nonlocal checks
        checks += 1
        if checks == 2:
            raise cancellation

    def reader(path, check_cancel):
        check_cancel()

    with pytest.raises(RuntimeError) as caught:
        scan_metadata.prepare_file(database, "test", path, reader, check)
    assert caught.value is cancellation


def test_probe_cancellation_reaps_real_child(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.ogg"
    path.write_bytes(b"OggS" + b"\0" * 30)
    original = subprocess.Popen
    children = []
    cancellation = RuntimeError("cancel probe")

    def start(command, **kwargs):
        child = original([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)
        children.append(child)
        return child

    def check():
        if children:
            raise cancellation

    monkeypatch.setattr(audio.subprocess, "Popen", start)
    monkeypatch.setattr(embedded_metadata, "resolve_ffmpeg", lambda: Path("ffmpeg"))
    with pytest.raises(RuntimeError) as caught:
        embedded_metadata.extract_metadata(path, check_cancel=check)
    assert caught.value is cancellation
    assert children[0].poll() is not None


def test_probe_resource_failure_is_not_reusable_unsupported(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.ogg"
    path.write_bytes(b"OggS" + b"\0" * 30)

    def exceed(*args, **kwargs):
        raise audio.FFmpegError("FFmpeg stdout limit exceeded")

    monkeypatch.setattr(embedded_metadata, "resolve_ffmpeg", lambda: Path("ffmpeg"))
    monkeypatch.setattr(embedded_metadata, "probe_audio_with_ffmpeg", exceed)
    with pytest.raises(audio.FFmpegError, match="limit"):
        embedded_metadata.extract_metadata(path)


def test_probe_missing_tool_is_explicitly_unsupported(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.ogg"
    path.write_bytes(b"OggS" + b"\0" * 30)
    monkeypatch.setattr(embedded_metadata, "resolve_ffmpeg", lambda: None)
    result = embedded_metadata.extract_metadata(path)
    assert result["state"] == "unsupported"
    assert "unavailable" in result["warnings"][0]


def test_ffmetadata_escapes_and_chapters(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.ogg"
    path.write_bytes(b"OggS" + b"\0" * 30)
    probe = {"technical": {}, "warnings": [], "metadata":
             ";FFMETADATA1\ncomment=metal\\=door\\;part\\#1\\\\path\\\nsecond line\n"
             "[CHAPTER]\nDESCRIPTION=not an audio description\n[STREAM]\nkeywords=door\n"}
    monkeypatch.setattr(embedded_metadata, "resolve_ffmpeg", lambda: Path("ffmpeg"))
    monkeypatch.setattr(embedded_metadata, "probe_audio_with_ffmpeg", lambda *args, **kwargs: probe)
    result = embedded_metadata.extract_metadata(path)
    assert result["fields"] == {"description": "metal=door;part#1\\path\nsecond line", "keywords": "door"}


def test_old_receipt_is_upgraded_without_overwriting_manual_tags(tmp_path, ffmpeg, database):
    path = synthetic(tmp_path, ffmpeg, ".aac", ("-c:a", "aac"))
    first = prepare(database, path)
    with connect(database) as connection:
        file_id = scan_metadata.persist_file(connection, "test", first)
        metadata = json.loads(connection.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (file_id,)).fetchone()[0])
        metadata["embedded_metadata"]["version"] = "embedded-tags-v1"
        connection.execute("UPDATE audio_details SET description='manual',metadata_json=?", (json.dumps(metadata),))
        connection.execute("UPDATE component_state SET version='embedded-tags-v1' WHERE component='metadata'")
    second = prepare(database, path)
    assert not second["reused"]
    with connect(database) as connection:
        scan_metadata.persist_file(connection, "test", second)
        assert connection.execute("SELECT description FROM audio_details").fetchone()[0] == "manual"
    assert prepare(database, path)["reused"]


def test_indexer_supplies_signal_only_decode_checkpoint(fixture, monkeypatch):
    from sfx_model_kit import desktop_indexer

    service, source, calls = fixture
    original = desktop_indexer.ClapRuntime.embed_audio
    observed = []

    def embed(instance, path):
        checkpoint = getattr(instance, "audio_check_cancel", None)
        assert callable(checkpoint)
        with monkeypatch.context() as patch:
            patch.setattr(service.jobs, "_yield_to_search", lambda *args: pytest.fail("decode must not wait for search"))
            checkpoint()
            service.jobs.requested_stop.set()
            try:
                with pytest.raises(desktop_indexer.ScanInterrupted):
                    checkpoint()
            finally:
                service.jobs.requested_stop.clear()
        observed.append(True)
        return original(instance, path)

    monkeypatch.setattr(desktop_indexer.ClapRuntime, "embed_audio", embed)
    assert run_scan(service, source)["state"] == "completed"
    assert observed == [True]


def test_indexer_supplies_signal_only_metadata_checkpoint(fixture, monkeypatch):
    from sfx_model_kit import desktop_indexer

    service, source, calls = fixture
    observed = []

    def reader(path, check_cancel=None):
        with monkeypatch.context() as patch:
            patch.setattr(service.jobs, "_yield_to_search", lambda *args: pytest.fail("probe must not wait for search"))
            check_cancel()
            service.jobs.requested_stop.set()
            try:
                with pytest.raises(desktop_indexer.ScanInterrupted):
                    check_cancel()
            finally:
                service.jobs.requested_stop.clear()
        observed.append(True)
        return {"state": "empty", "fields": {}, "warnings": []}

    monkeypatch.setattr(desktop_indexer, "read_metadata", reader)
    assert run_scan(service, source)["state"] == "completed"
    assert observed == [True]

import json
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit import desktop_store as store
from sfx_model_kit import scan_metadata
from sfx_model_kit.index_progress import IndexProgress


def extraction(description="old embedded text"):
    return {
        "version": 1,
        "state": "extracted",
        "fields": {"description": description},
        "provenance": {},
        "warnings": [],
    }


@pytest.fixture
def harness(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    database = data / "app.sqlite3"
    package = Path(store.__file__).parent
    with sqlite3.connect(database) as connection:
        connection.executescript((package / "desktop_initial_schema.sql").read_text())
        connection.executescript((package / "desktop_schema.sql").read_text())
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 8
    source = tmp_path / "synthetic"
    source.mkdir()
    audio = source / "fake.wav"
    audio.write_bytes(b"not real audio")
    calls = {"audio": 0, "ucs": 0, "metadata": 0}

    class Runtime:
        def __init__(self, *args, **kwargs):
            pass

        def embed_audio(self, path):
            calls["audio"] += 1
            vector = np.zeros((1, 512), dtype=np.float32)
            vector[0, 0] = 1
            return vector

    class Classifier:
        def __init__(self, *args, **kwargs):
            pass

        def classify(self, embedding, top_k):
            calls["ucs"] += 1
            return [[{
                "catid": "OLD", "category_en": "Old",
                "subcategory_en": "Sound", "confidence": 0.8,
            }]]

    def reader(path, check_cancel=None):
        calls["metadata"] += 1
        if check_cancel:
            check_cancel()
        return extraction()

    monkeypatch.setattr(indexer, "ClapRuntime", Runtime)
    monkeypatch.setattr(indexer, "UCSModels", Classifier)
    monkeypatch.setattr(indexer, "read_metadata", reader)
    monkeypatch.setattr(
        scan_metadata.sf, "info",
        lambda path: SimpleNamespace(duration=1, samplerate=48000, channels=1),
    )
    service = SimpleNamespace(
        database=database, data_root=data, model_root=tmp_path / "no-models",
        model_hashes={"fake": "fake"}, _model_lock=threading.RLock(),
    )
    manager = indexer.IndexManager(service)

    def run(job_id):
        with store.connect(database) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO libraries(id,name,root_path,status,created_at,updated_at) "
                "VALUES('lib','Synthetic',?,'scanning',?,?)",
                (str(source), store.now(), store.now()),
            )
            connection.execute(
                "INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES(?,'lib','scanning',?)",
                (job_id, store.now()),
            )
        manager.progress = IndexProgress(data, job_id)
        manager._run(job_id, "lib", source)
        return next(job for job in manager.status() if job["id"] == job_id)

    def details():
        with store.connect(database) as connection:
            return dict(connection.execute("SELECT * FROM audio_details").fetchone())

    return SimpleNamespace(
        run=run, details=details, manager=manager, calls=calls,
        audio=audio, database=database, data=data,
    )


def test_changed_source_ucs_failure_remains_retryable(harness, monkeypatch):
    assert harness.run("first")["state"] == "completed"
    harness.audio.write_bytes(b"different longer synthetic payload")
    original = indexer.UCSModels.classify

    def fail(*args, **kwargs):
        raise ValueError("transient classifier failure")

    monkeypatch.setattr(indexer.UCSModels, "classify", fail)
    second = harness.run("second")
    assert second["progress"]["vectors"]["written"] == 1
    assert second["progress"]["ucs"]["failed"] == 1
    monkeypatch.setattr(indexer.UCSModels, "classify", original)
    third = harness.run("third")
    assert third["state"] == "completed"
    assert third["progress"]["ucs"]["written"] == 1
    assert third["progress"]["ucs"]["reused"] == 0
    assert third["progress"]["vectors"]["reused"] == 1
    assert harness.calls["audio"] == harness.calls["ucs"] == 2
    with store.connect(harness.database) as connection:
        receipt = connection.execute("SELECT state FROM component_state WHERE component='ucs'").fetchone()
    assert receipt is not None and receipt["state"] == "complete"


def test_transient_metadata_failure_retains_field_ownership(harness, monkeypatch):
    assert harness.run("first")["state"] == "completed"
    harness.audio.write_bytes(b"different longer synthetic payload")

    def fail(*args, **kwargs):
        raise ValueError("transient metadata failure")

    monkeypatch.setattr(indexer, "read_metadata", fail)
    assert harness.run("second")["progress"]["metadata"]["failed"] == 1
    assert harness.details()["description"] == "old embedded text"
    monkeypatch.setattr(
        indexer, "read_metadata",
        lambda *args, **kwargs: extraction("new embedded text"),
    )
    third = harness.run("third")
    details = harness.details()
    receipt = json.loads(details["metadata_json"])["embedded_metadata"]
    assert third["state"] == "completed"
    assert third["progress"]["metadata"]["extracted"] == 1
    assert details["description"] == "new embedded text"
    assert receipt["applied"]["description"] == "new embedded text"
    assert third["progress"]["vectors"]["reused"] == 1
    assert harness.calls["audio"] == 2


def test_unsupported_metadata_retains_extracted_fields_and_ownership(harness, monkeypatch):
    assert harness.run("first")["state"] == "completed"
    harness.audio.write_bytes(b"different unsupported synthetic payload")
    monkeypatch.setattr(indexer, "read_metadata", lambda *args, **kwargs: {
        "version": 1, "state": "unsupported", "fields": {},
        "provenance": {}, "warnings": ["unsupported metadata container"],
    })
    second = harness.run("second")
    details = harness.details()
    receipt = json.loads(details["metadata_json"])["embedded_metadata"]
    assert second["state"] == "completed"
    assert second["progress"]["metadata"]["unsupported"] == 1
    assert second["progress"]["metadata"]["failed"] == 0
    assert receipt["state"] == "unsupported"
    assert details["description"] == "old embedded text"
    assert receipt["applied"]["description"] == "old embedded text"
    harness.audio.write_bytes(b"third supported synthetic payload with new embedded tags")
    monkeypatch.setattr(
        indexer, "read_metadata",
        lambda *args, **kwargs: extraction("new embedded text"),
    )
    assert harness.run("third")["state"] == "completed"
    details = harness.details()
    receipt = json.loads(details["metadata_json"])["embedded_metadata"]
    assert details["description"] == "new embedded text"
    assert receipt["applied"]["description"] == "new embedded text"


def test_missing_active_matrix_is_not_reported_as_reused(harness):
    assert harness.run("first")["state"] == "completed"
    with store.connect(harness.database) as connection:
        matrix = Path(connection.execute("SELECT matrix_path FROM vector_generations").fetchone()[0])
    assert matrix.resolve().is_relative_to(harness.data.resolve())
    matrix.unlink()
    second = harness.run("second")
    assert second["progress"]["vectors"]["total"] == 1
    assert second["progress"]["vectors"]["reused"] == 0


def test_progress_publish_failure_does_not_double_count_file(harness, monkeypatch):
    original_save = IndexProgress.save
    original_replace = Path.replace
    injected = False

    def save_immediately(progress, force=False):
        return original_save(progress, force=True)

    def fail_first_metadata_publish(path, target):
        nonlocal injected
        if not injected and Path(target).parent == harness.data / "index-progress":
            payload = json.loads(path.read_text(encoding="utf8"))
            if payload["stage"] == "metadata" and payload["metadata"]["processed"] == 1:
                injected = True
                raise PermissionError("simulated one-off receipt replace failure")
        return original_replace(path, target)

    monkeypatch.setattr(IndexProgress, "save", save_immediately)
    monkeypatch.setattr(Path, "replace", fail_first_metadata_publish)
    result = harness.run("first")
    counts = json.loads(harness.manager.progress.path.read_text(encoding="utf8"))["metadata"]
    assert injected
    assert result["state"] == "completed"
    assert harness.details()["description"] == "old embedded text"
    assert counts["processed"] == 1
    assert counts["extracted"] == 1
    assert counts["failed"] == 0
    assert counts["total"] is None or counts["processed"] <= counts["total"]
    assert result["progress"]["metadata"] == counts


def test_locked_progress_receipt_does_not_stop_indexing(harness, monkeypatch):
    original_replace = Path.replace

    def deny_receipt_replace(path, target):
        if Path(target).parent == harness.data / "index-progress":
            raise PermissionError("receipt reader holds file")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", deny_receipt_replace)
    result = harness.run("locked-progress")
    assert result["state"] == "completed"
    assert result["progress"]["vectors"]["written"] == 1
    assert result["progress"]["ucs"]["written"] == 1
    assert result["progress"]["metadata"]["processed"] == 1
    assert result["progress"]["persistenceWarning"] in result["error"]

    def unexpected_read(*args):
        raise AssertionError("Live status must not reopen its progress receipt")

    monkeypatch.setattr(indexer, "read_progress", unexpected_read)
    assert harness.manager.status()[0]["progress"]["vectors"]["written"] == 1


def test_unreadable_subdirectory_does_not_stop_other_files(harness, monkeypatch):
    original_walk = indexer.os.walk

    def partial_walk(root, **kwargs):
        kwargs["onerror"](PermissionError(13, "Unreadable subdirectory", str(root / "offline")))
        yield from original_walk(root, **kwargs)

    monkeypatch.setattr(indexer.os, "walk", partial_walk)
    result = harness.run("partial-directory")
    assert result["state"] == "completed"
    assert result["progress"]["vectors"]["written"] == 1
    assert result["progress"]["recentErrors"][0]["stage"] == "walk"


def test_malformed_technical_header_does_not_stop_other_files(harness, monkeypatch):
    (harness.audio.parent / "healthy.wav").write_bytes(b"healthy synthetic")
    original_info = scan_metadata.sf.info

    def info(path):
        if Path(path) == harness.audio:
            raise OverflowError("Invalid sample count in damaged header")
        return original_info(path)

    monkeypatch.setattr(scan_metadata.sf, "info", info)
    result = harness.run("bad-header")
    assert result["state"] == "completed"
    assert result["progress"]["metadata"]["failed"] == 1
    assert result["progress"]["metadata"]["processed"] == 2
    assert result["progress"]["vectors"]["written"] == 1


@pytest.mark.parametrize("invalid", [float("nan"), 0.0])
def test_invalid_embedding_cannot_poison_healthy_batch(harness, monkeypatch, invalid):
    (harness.audio.parent / "healthy.wav").write_bytes(b"healthy synthetic")
    original_embed = indexer.ClapRuntime.embed_audio

    def embed(runtime, path):
        if Path(path) == harness.audio:
            return np.full((1, 512), invalid, dtype=np.float32)
        return original_embed(runtime, path)

    monkeypatch.setattr(indexer.ClapRuntime, "embed_audio", embed)
    result = harness.run("invalid-vector")
    assert result["state"] == "completed"
    assert result["progress"]["vectors"]["written"] == 1
    assert result["progress"]["vectors"]["failed"] == 1
    assert result["progress"]["vectors"]["processed"] == 2
    assert result["progress"]["ucs"]["processed"] == 2


def test_source_disappearing_at_batch_commit_keeps_other_vectors(harness, monkeypatch):
    (harness.audio.parent / "healthy.wav").write_bytes(b"healthy synthetic")
    original_write = harness.manager._write_generation
    injected = False

    def write(*args, **kwargs):
        nonlocal injected
        if not injected:
            injected = True
            harness.audio.unlink()
        return original_write(*args, **kwargs)

    monkeypatch.setattr(harness.manager, "_write_generation", write)
    result = harness.run("source-gone")
    assert injected
    assert result["state"] == "completed"
    assert result["progress"]["vectors"]["written"] == 1
    assert result["progress"]["vectors"]["failed"] == 1
    assert result["progress"]["ucs"]["written"] == 1
    assert result["progress"]["ucs"]["failed"] == 1
    assert result["progress"]["ucs"]["processed"] == 2
    with store.connect(harness.database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 1


def test_output_storage_failure_is_not_misreported_as_bad_audio(harness, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("Output drive full")

    monkeypatch.setattr(harness.manager, "_write_generation", fail)
    result = harness.run("storage-failure")
    assert result["state"] == "failed"
    assert "Output drive full" in result["error"]
    assert result["progress"]["vectors"]["failed"] == 0


def test_database_failure_is_not_skipped_as_bad_audio(harness, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("database unavailable")

    monkeypatch.setattr(indexer, "prepare_file", fail)
    result = harness.run("database-failure")
    assert result["state"] == "failed"
    assert result["progress"]["metadata"]["failed"] == 0


def test_decode_failure_skips_file_and_finishes_remaining_batches(harness, monkeypatch):
    for position in range(18):
        (harness.audio.parent / f"healthy-{position:02}.wav").write_bytes(b"healthy synthetic")
    original_embed = indexer.ClapRuntime.embed_audio

    def embed(runtime, path):
        if Path(path) == harness.audio:
            raise RuntimeError("Decoder rejected damaged audio")
        return original_embed(runtime, path)

    monkeypatch.setattr(indexer.ClapRuntime, "embed_audio", embed)
    result = harness.run("decode-failure")
    assert result["state"] == "completed"
    assert result["progress"]["vectors"]["written"] == 18
    assert result["progress"]["vectors"]["failed"] == 1
    assert result["progress"]["vectors"]["processed"] == 19
    assert result["progress"]["ucs"]["processed"] == 19


def test_source_commit_failure_after_ucs_failure_is_counted_once(harness, monkeypatch):
    def classify(*args, **kwargs):
        raise ValueError("Failed UCS classification")

    original_write = harness.manager._write_generation

    def write(*args, **kwargs):
        harness.audio.unlink(missing_ok=True)
        return original_write(*args, **kwargs)

    monkeypatch.setattr(indexer.UCSModels, "classify", classify)
    monkeypatch.setattr(harness.manager, "_write_generation", write)
    result = harness.run("two-components-failed")
    assert result["state"] == "completed"
    for stage in ("vectors", "ucs"):
        assert result["progress"][stage]["failed"] == 1
        assert result["progress"][stage]["processed"] == 1
        assert result["progress"][stage]["written"] == 0


def test_unreadable_directory_preserves_unseen_existing_index(harness, monkeypatch):
    assert harness.run("first")["state"] == "completed"

    def failed_walk(root, **kwargs):
        kwargs["onerror"](PermissionError(13, "Unreadable directory", str(root)))
        return iter(())

    monkeypatch.setattr(indexer.os, "walk", failed_walk)
    result = harness.run("unseen")
    assert result["state"] == "completed"
    with store.connect(harness.database) as connection:
        assert connection.execute("SELECT available FROM audio_files").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 1


def test_manual_pause_inside_encoding_is_not_a_bad_file(harness, monkeypatch):
    def embed(runtime, path):
        harness.manager.control("manual-pause", "pause")
        harness.manager._check("manual-pause")

    monkeypatch.setattr(indexer.ClapRuntime, "embed_audio", embed)
    result = harness.run("manual-pause")
    assert result["state"] == "paused"
    assert result["progress"]["vectors"]["failed"] == 0

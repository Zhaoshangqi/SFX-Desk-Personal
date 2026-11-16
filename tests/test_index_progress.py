import json
import sqlite3
import threading
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit import desktop_store as store
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    calls = {"audio": 0, "ucs": 0, "metadata": 0}

    class Runtime:
        def __init__(self, *args, **kwargs):
            pass

        def embed_audio(self, path):
            calls["audio"] += 1
            matrix = np.zeros((1, 512), dtype=np.float32)
            matrix[0, 0] = 1
            return matrix

    class UCS:
        def __init__(self, *args, **kwargs):
            pass

        def classify(self, embedding, top_k):
            calls["ucs"] += 1
            return [[{"catid": "AIRBlow", "category_en": "AIR", "subcategory_en": "BLOW", "confidence": .7}]]

    monkeypatch.setattr(indexer, "ClapRuntime", Runtime)
    monkeypatch.setattr(indexer, "UCSModels", UCS)
    monkeypatch.setattr(store, "verify_models", lambda *args: {"fixture": "hash"})
    monkeypatch.setattr(indexer, "read_metadata", lambda *args, **kwargs: {"version": 1, "state": "empty", "fields": {}, "provenance": {}, "warnings": []})
    data = tmp_path / "data"
    data.mkdir()
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript((Path(__file__).parents[1] / "src/sfx_model_kit/desktop_initial_schema.sql").read_text())
    source = tmp_path / "audio"
    source.mkdir()
    sf.write(source / "tagged.wav", np.zeros(480), 48000)
    service = DesktopService(data, tmp_path / "models")
    yield service, source, calls
    service.close()


def run_scan(service, source):
    job = service.jobs.start(str(source))
    service.jobs.thread.join(15)
    assert not service.jobs.thread.is_alive()
    return next(item for item in service.jobs.status() if item["id"] == job["jobId"])


def test_metadata_backfill_and_progress_reuse_existing_vectors(fixture, monkeypatch):
    service, source, calls = fixture
    first = run_scan(service, source)
    file_id = service.search()["results"][0]["id"]
    before = digest(source / "tagged.wav")
    with connect(service.database) as connection:
        connection.execute("DELETE FROM component_state WHERE component='metadata'")
        connection.execute("UPDATE audio_details SET metadata_json='{}'")

    def extract(path, check_cancel=None):
        calls["metadata"] += 1
        return {"version": 1, "state": "extracted", "fields": {"description": "Soft metal armor friction", "keywords": "armor;cloth"}, "provenance": {"description": "iXML:DESCRIPTION", "keywords": "iXML:KEYWORDS"}, "warnings": []}

    monkeypatch.setattr(indexer, "read_metadata", extract, raising=False)
    job = run_scan(service, source)
    assert service.detail(file_id)["description"] == "Soft metal armor friction"
    progress = job["progress"]
    assert progress["metadata"]["extracted"] == 1
    assert progress["metadata"]["description"] == progress["metadata"]["keywords"] == 1
    assert progress["vectors"]["reused"] == progress["ucs"]["reused"] == 1
    assert progress["vectors"]["written"] == 0
    assert calls["audio"] == calls["ucs"] == calls["metadata"] == 1
    assert service.search("friction", mode="keyword")["total"] == 1
    assert digest(source / "tagged.wav") == before
    repeated = run_scan(service, source)
    assert calls["metadata"] == 1
    assert repeated["progress"]["metadata"]["reused"] == 1
    assert repeated["progress"]["runId"] != progress["runId"]


def test_empty_unsupported_failure_are_distinct_and_persist(fixture, monkeypatch):
    service, source, calls = fixture
    sf.write(source / "empty.wav", np.zeros(480), 48000)
    sf.write(source / "unsupported.wav", np.zeros(480), 48000)

    def extract(path, check_cancel=None):
        if Path(path).name == "tagged.wav":
            raise ValueError("Corrupt metadata fixture")
        return {"version": 1, "state": "unsupported" if Path(path).stem == "unsupported" else "empty", "fields": {}, "provenance": {}, "warnings": []}

    monkeypatch.setattr(indexer, "read_metadata", extract, raising=False)
    job = run_scan(service, source)
    progress = job["progress"]
    assert job["state"] == "completed"
    assert progress["metadata"]["processed"] == 3
    assert progress["metadata"]["empty"] == progress["metadata"]["unsupported"] == progress["metadata"]["failed"] == 1
    assert progress["vectors"]["written"] == progress["ucs"]["written"] == 3
    assert progress["recentErrors"][0]["stage"] == "metadata"
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM scan_failures WHERE error_code='metadata'").fetchone()[0] == 1
    service.jobs = indexer.IndexManager(service)
    assert service.jobs.status()[0]["progress"] == progress


def test_metadata_read_does_not_hold_database_write_lock(fixture, monkeypatch):
    service, source, calls = fixture
    entered = threading.Event()
    release = threading.Event()

    def extract(path, check_cancel=None):
        entered.set()
        assert release.wait(5)
        return {"version": 1, "state": "empty", "fields": {}, "provenance": {}, "warnings": []}

    monkeypatch.setattr(indexer, "read_metadata", extract, raising=False)
    service.jobs.start(str(source))
    try:
        assert entered.wait(3)
        with sqlite3.connect(service.database, timeout=.1) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("INSERT INTO app_settings VALUES('ui-remains-responsive','{}','now')")
    finally:
        release.set()
        service.jobs.thread.join(10)


def test_metadata_failure_does_not_overwrite_existing_description(fixture, monkeypatch):
    service, source, calls = fixture
    run_scan(service, source)
    file_id = service.search()["results"][0]["id"]
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET description='My manual description',metadata_json='{}' WHERE file_id=?", (file_id,))
        connection.execute("DELETE FROM component_state WHERE component='metadata'")
    monkeypatch.setattr(indexer, "read_metadata", lambda *args, **kwargs: {"version": 1, "state": "extracted", "fields": {"description": "Embedded description"}, "provenance": {}, "warnings": []}, raising=False)
    job = run_scan(service, source)
    assert service.detail(file_id)["description"] == "My manual description"
    assert service.detail(file_id)["metadata"]["embedded_metadata"]["fields"]["description"] == "Embedded description"
    assert calls["audio"] == 1


def test_ucs_only_backfill_reuses_vector(fixture):
    service, source, calls = fixture
    run_scan(service, source)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET ucs_catid='',ucs_category='',ucs_subcategory=''")
        connection.execute("DELETE FROM component_state WHERE component='ucs'")
    job = run_scan(service, source)
    assert calls["audio"] == 1 and calls["ucs"] == 2
    assert job["progress"]["ucs"]["written"] == 1
    assert job["progress"]["vectors"]["reused"] == 1


def test_pause_during_metadata_keeps_unknown_total_and_resumes(fixture, monkeypatch):
    service, source, calls = fixture
    entered = threading.Event()
    release = threading.Event()

    def extract(path, check_cancel=None):
        entered.set()
        assert release.wait(5)
        check_cancel()
        return {"version": 1, "state": "empty", "fields": {}, "provenance": {}, "warnings": []}

    monkeypatch.setattr(indexer, "read_metadata", extract)
    job = service.jobs.start(str(source))
    try:
        assert entered.wait(3)
        service.jobs.control(job["jobId"], "pause")
    finally:
        release.set()
        service.jobs.thread.join(10)
    paused = service.jobs.status()[0]
    assert paused["state"] == "paused"
    assert not paused["progress"]["discoveryComplete"]
    assert paused["progress"]["metadata"]["processed"] == 0
    assert calls["audio"] == 0
    service.jobs.control(job["jobId"], "resume")
    service.jobs.thread.join(10)
    assert service.jobs.status()[0]["state"] == "completed"
    assert calls["audio"] == calls["ucs"] == 1


def test_ucs_failure_preserves_committed_vector_and_can_retry(fixture, monkeypatch):
    service, source, calls = fixture
    original = indexer.UCSModels.classify
    monkeypatch.setattr(indexer.UCSModels, "classify", lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("UCS failed")))
    job = run_scan(service, source)
    assert job["progress"]["vectors"]["written"] == 1
    assert job["progress"]["ucs"]["failed"] == 1
    assert job["progress"]["ucs"]["written"] == 0
    monkeypatch.setattr(indexer.UCSModels, "classify", original)
    repeated = run_scan(service, source)
    assert calls["audio"] == 1
    assert repeated["progress"]["ucs"]["written"] == 1


@pytest.mark.parametrize("payload", ["[]", "null", "{", '{"version":1,"jobId":"job"}'])
def test_malformed_progress_is_unknown_not_false_completion(tmp_path, payload):
    from sfx_model_kit.index_progress import read_progress, receipt_path
    target = receipt_path(tmp_path, "job")
    target.parent.mkdir()
    target.write_text(payload)
    assert read_progress(tmp_path, "job") is None


@pytest.mark.parametrize("existing_vector", [False, True])
def test_source_change_after_metadata_is_not_encoded_or_classified_as_current(fixture, monkeypatch, existing_vector):
    service, source, calls = fixture
    if existing_vector:
        run_scan(service, source)
        with connect(service.database) as connection:
            connection.execute("UPDATE audio_details SET ucs_catid=''")
    original = service.jobs._pending

    def change_after_discovery(library_id, *args, **kwargs):
        result = original(library_id, *args, **kwargs)
        sf.write(source / "tagged.wav", np.zeros(960), 48000)
        return result

    monkeypatch.setattr(service.jobs, "_pending", change_after_discovery)
    job = run_scan(service, source)
    assert calls["audio"] == int(existing_vector)
    assert calls["ucs"] == int(existing_vector)
    assert job["progress"]["ucs"]["written"] == 0
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 0


def test_changed_source_at_activation_is_skipped_without_written_count_or_orphan(fixture, monkeypatch):
    service, source, calls = fixture
    original = indexer.validate_matrix

    def change_before_commit(path, count):
        original(path, count)
        sf.write(source / "tagged.wav", np.zeros(960), 48000)

    monkeypatch.setattr(indexer, "validate_matrix", change_before_commit)
    job = run_scan(service, source)
    assert job["state"] == "completed"
    assert job["progress"]["vectors"]["failed"] == job["progress"]["ucs"]["failed"] == 1
    assert job["progress"]["vectors"]["written"] == job["progress"]["ucs"]["written"] == 0
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 0
    assert not list((service.data_root / "libraries").rglob("vectors.bin"))


def test_unstable_metadata_does_not_claim_reused_semantics(fixture, monkeypatch):
    service, source, calls = fixture
    run_scan(service, source)
    with connect(service.database) as connection:
        connection.execute("DELETE FROM component_state WHERE component='metadata'")

    def changing_reader(path, check_cancel=None):
        sf.write(path, np.zeros(960), 48000)
        return {"version": 1, "state": "empty", "fields": {}, "provenance": {}, "warnings": []}

    monkeypatch.setattr(indexer, "read_metadata", changing_reader)
    job = run_scan(service, source)
    assert job["progress"]["metadata"]["failed"] == 1
    assert job["progress"]["vectors"]["reused"] == 0
    assert job["progress"]["ucs"]["reused"] == 0
    assert calls["audio"] == 1

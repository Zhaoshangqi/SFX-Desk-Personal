import json
import sqlite3
from pathlib import Path

import numpy as np
import soundfile as sf
import pytest
import threading
from types import SimpleNamespace

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest


def test_incremental_scan_preserves_ids_vectors_and_annotations(tmp_path, monkeypatch):
    import sfx_model_kit.desktop_indexer as indexer
    import sfx_model_kit.desktop_store as store

    class Runtime:
        calls = 0

        def __init__(self, *args, **kwargs):
            pass

        def embed_audio(self, path):
            Runtime.calls += 1
            vector = np.zeros((1, 512), dtype=np.float32)
            vector[0, 0] = 1
            return vector

    class UCS:
        def __init__(self, *args, **kwargs):
            pass

        def classify(self, embedding, top_k):
            return [[{"catid": "TEST", "category_en": "Test", "subcategory_en": "Sound", "confidence": 0.8}]]

    monkeypatch.setattr(indexer, "ClapRuntime", Runtime)
    monkeypatch.setattr(indexer, "UCSModels", UCS)
    monkeypatch.setattr(store, "verify_models", lambda *args: {"test": "fixture"})
    data = tmp_path / "data"
    data.mkdir()
    initial = Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript(initial.read_text())
    source = tmp_path / "audio"
    source.mkdir()
    audio = source / "tone.wav"
    sf.write(audio, np.zeros(4800), 48000)
    original = digest(audio)
    service = DesktopService(data, tmp_path / "models")
    job = service.jobs.start(str(source))
    service.jobs.thread.join(timeout=30)
    assert not service.jobs.thread.is_alive()
    assert service.jobs.status()[0]["state"] == "completed"
    first = service.search()["results"][0]
    service.annotate(first["id"], favorite=True, tags=["keep"])
    service.jobs.start(str(source))
    service.jobs.thread.join(timeout=30)
    assert service.jobs.status()[0]["total"] == 0
    assert Runtime.calls == 1
    assert service.search()["results"][0]["id"] == first["id"]
    assert service.detail(first["id"])["tags"] == ["keep"]
    assert digest(audio) == original
    sf.write(audio, np.zeros(9600), 48000)
    service.jobs.start(str(source))
    service.jobs.thread.join(timeout=30)
    assert Runtime.calls == 2
    assert service.detail(first["id"])["favorite"]
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 1
    audio.unlink()
    service.jobs.start(str(source))
    service.jobs.thread.join(timeout=30)
    assert not service.search()["results"]
    assert service.detail(first["id"])["favorite"]
    service.close()


@pytest.mark.parametrize("boundary", ["verify", "runtime", "embed", "classify", "load_existing"])
def test_index_yields_and_cancels_between_expensive_steps(tmp_path, monkeypatch, boundary):
    from sfx_model_kit import desktop_indexer as module, desktop_store as store
    from sfx_model_kit.search_priority import SearchPriority

    audio = tmp_path / "source.wav"
    audio.write_bytes(b"fixture")
    vector = np.zeros(512, dtype=np.float32)
    vector[0] = 1
    priority = SearchPriority()
    manager = module.IndexManager.__new__(module.IndexManager)
    manager.service = SimpleNamespace(
        search_priority=priority, model_hashes=None, model_root=tmp_path,
        _model_lock=threading.Lock(),
    )
    manager.progress = SimpleNamespace(stage=lambda *args, **kwargs: None)
    steps = []
    entered = threading.Event()
    release = threading.Event()
    cancelled = threading.Event()
    failures = []

    def step(name, result):
        steps.append(name)
        if name == boundary:
            entered.set()
            assert release.wait(3)
        return result

    def check(job_id):
        if cancelled.is_set():
            raise module.ScanInterrupted()

    manager._check = check
    manager._validate_source = lambda *args: None
    manager._flush_vectors = lambda *args: steps.append("flush")
    manager._load_existing_vector = lambda row: step("load_existing", vector)
    monkeypatch.setattr(store, "verify_models", lambda *args: step("verify", {}))
    monkeypatch.setattr(module, "ClapRuntime", lambda *args, **kwargs: step(
        "runtime", SimpleNamespace(embed_audio=lambda path: step("embed", [vector]))))
    monkeypatch.setattr(module, "UCSModels", lambda *args, **kwargs: step(
        "ucs_model", SimpleNamespace(classify=lambda *args, **kwargs: step("classify", [[{"catid": "TEST"}]]))))
    row = {"id": 1, "path": str(audio)}

    def index():
        try:
            manager._index("job", "library", [] if boundary == "load_existing" else [row],
                           [row] if boundary == "load_existing" else [])
        except module.ScanInterrupted:
            pass
        except BaseException as error:
            failures.append(error)

    worker = threading.Thread(target=index, daemon=True)
    try:
        worker.start()
        assert entered.wait(1)
        with priority.foreground():
            release.set()
            try:
                worker.join(.1)
                assert worker.is_alive(), steps
                assert steps[-1] == boundary
            finally:
                cancelled.set()
                worker.join(1)
            assert not worker.is_alive()
    finally:
        release.set()
        worker.join(3)
    assert steps[steps.index(boundary) + 1:] in ([], ["flush"])
    assert failures == []


@pytest.mark.parametrize("operation", ["metadata", "discover"])
def test_scan_yields_before_processing_files(tmp_path, monkeypatch, operation):
    from sfx_model_kit import desktop_indexer as module
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    manager = module.IndexManager.__new__(module.IndexManager)
    manager.service = SimpleNamespace(search_priority=priority)
    def unexpected_work(*args, **kwargs):
        raise AssertionError("Background processing started during foreground search")

    manager.progress = SimpleNamespace(stage=unexpected_work, value={"discovered": 0})
    cancelled = threading.Event()
    checked = threading.Event()
    failures = []
    audio = tmp_path / "fixture.wav"
    audio.write_bytes(b"fixture")

    def check(job_id):
        checked.set()
        if cancelled.is_set():
            raise module.ScanInterrupted()

    manager._check = check

    def scan():
        try:
            if operation == "metadata":
                manager._scan_batch("library", [audio], "job")
            else:
                manager._discover("job", "library", tmp_path)
        except module.ScanInterrupted:
            pass
        except BaseException as error:
            failures.append(error)

    with priority.foreground():
        worker = threading.Thread(target=scan, daemon=True)
        worker.start()
        try:
            assert checked.wait(1)
            worker.join(.1)
            assert worker.is_alive(), failures
        finally:
            cancelled.set()
            worker.join(2)
    assert not worker.is_alive()
    assert failures == []


def test_pending_generation_validation_yields_to_search(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from sfx_model_kit import desktop_indexer as module
    from sfx_model_kit.search_priority import SearchPriority

    row = dict(id=1, path=str(tmp_path / "audio.wav"), generation_id="generation",
               matrix_path=str(tmp_path / "vectors.bin"), row_count=1, row_index=0,
               ucs_catid="TEST", ucs_state="complete", source_id=None)

    @contextmanager
    def connection(database):
        yield SimpleNamespace(execute=lambda *args: [row])

    monkeypatch.setattr(module, "connect", connection)
    validated = threading.Event()
    monkeypatch.setattr(module, "validate_matrix", lambda *args: validated.set())
    priority = SearchPriority()
    manager = module.IndexManager.__new__(module.IndexManager)
    manager.service = SimpleNamespace(search_priority=priority, database=tmp_path / "unused.sqlite")
    manager.blocked_paths = set()
    manager.progress = SimpleNamespace(value={"jobId": "job", "vectors": {}, "ucs": {}})
    checked = threading.Event()
    manager._check = lambda job_id: checked.set()
    failures = []

    def plan():
        try:
            assert manager._pending("library") == ([], [])
        except BaseException as error:
            failures.append(error)

    worker = threading.Thread(target=plan, daemon=True)
    try:
        with priority.foreground():
            worker.start()
            assert checked.wait(1)
            assert not validated.wait(.1)
    finally:
        worker.join(2)
    assert not worker.is_alive()
    assert validated.is_set()
    assert failures == []


@pytest.mark.parametrize("outcome", ["complete", "storage_error", "cancel"])
def test_flush_maintenance_runs_only_after_durable_batch_and_preserves_status(tmp_path, monkeypatch, outcome):
    from contextlib import contextmanager
    from sfx_model_kit import desktop_indexer as module, index_maintenance
    from sfx_model_kit.index_progress import IndexProgress

    events = []

    @contextmanager
    def connection(database):
        yield SimpleNamespace(execute=lambda *args: events.append("job_count"))

    monkeypatch.setattr(module, "connect", connection)
    manager = module.IndexManager.__new__(module.IndexManager)
    manager.service = SimpleNamespace(database=tmp_path / "unused.sqlite", data_root=tmp_path)
    manager.progress = IndexProgress(tmp_path, "job")
    manager._commit_vectors = lambda *args: events.append("durable")
    manager._yield_to_search = lambda job_id: events.append("yield")
    records = [(1, None, None, None)]

    def maintenance(instance, library_id, check_cancel, cancel_check=None):
        assert records == []
        assert events[:2] == ["durable", "job_count"]
        assert manager.progress.snapshot()["vectors"]["written"] == 1
        check_cancel()
        events.append("maintenance")
        if outcome == "storage_error":
            raise OSError("fixture storage busy")
        if outcome == "cancel":
            raise module.ScanInterrupted()
        return {"state": "compacted"}

    monkeypatch.setattr(index_maintenance.IncrementalMaintenance, "_step", maintenance)
    if outcome == "cancel":
        with pytest.raises(module.ScanInterrupted):
            manager._flush_vectors("job", "library", records, {})
    else:
        manager._flush_vectors("job", "library", records, {})
        expected = {"state": "deferred_error", "error": "fixture storage busy"} if outcome == "storage_error" else {"state": "compacted"}
        assert manager.progress.snapshot()["maintenance"] == expected
        records.append((2, None, None, None))
        manager._flush_vectors("job", "library", records, {})
        assert manager.progress.snapshot()["maintenance"] == expected
    assert "maintenance" in events
    assert records == []
    before = list(events)
    manager._flush_vectors("job", "library", records, {})
    assert events == before

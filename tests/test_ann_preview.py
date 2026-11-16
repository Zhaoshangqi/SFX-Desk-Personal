from contextlib import closing
import importlib
from pathlib import Path
import sqlite3
import threading
import time

import numpy as np
import pytest

from sfx_model_kit import candidate_index
from sfx_model_kit.desktop_store import SPACE
from sfx_model_kit.search_priority import SearchPriority
from test_candidate_index import FakeIndex
from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_library, add_file


def test_preview_api_never_weakens_authoritative_quality_gate(tmp_path):
    vectors = np.eye(8, dtype=np.float32)
    identity = candidate_index.GenerationIdentity.from_vectors("fixture", "one", vectors)
    index = candidate_index.CandidateIndex.build(tmp_path / "index", identity, vectors, np.arange(8), backend_factory=FakeIndex)
    result = index.preview(vectors[0], candidate_count=4, limit=2)
    assert result.available and result.reason == "provisional_uncertified"
    assert result.full_total is None and result.row_indices[0] == 0
    assert result.scores[0] == 1.0
    assert index.search(vectors[0], enabled=True, candidate_count=4, limit=2).reason == "quality_unavailable"
    assert index.preview(vectors[0], candidate_count=4097).available is False


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    api = importlib.import_module("sfx_model_kit.ann_preview")
    monkeypatch.setattr(candidate_index, "_usearch_factory", lambda: FakeIndex)
    monkeypatch.setattr(api, "MAX_DELTA_ROWS", 4)
    database = tmp_path / "app.sqlite3"
    vectors = np.random.default_rng(9).normal(size=(48, 512)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    matrix = tmp_path / "vectors.bin"
    vectors.tofile(matrix)
    with closing(sqlite3.connect(":memory:")) as source:
        source.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA)
        add_library(source)
        for identifier in range(1, 49):
            add_file(source, identifier)
        source.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,created_at) VALUES('base','library',?,512,'active',48,?,'now')", (SPACE, str(matrix)))
        source.executemany("INSERT INTO vector_rows VALUES('base',?,?)", [(position, position + 1) for position in range(48)])
        source.commit()
        with closing(sqlite3.connect(database)) as target:
            source.backup(target)
    return api, database, tmp_path, vectors


def ready(manager):
    manager.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        state = manager.status()
        if state["state"] in ("ready", "unavailable"):
            assert state["state"] == "ready", state
            return
        time.sleep(.01)
    pytest.fail(str(manager.status()))


def search(manager, database, query, allowed=None, limit=5):
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("BEGIN")
        return manager.search(connection, query, set(range(1, 49)) if allowed is None else allowed, limit)


def test_background_build_reopen_and_no_foreground_hash(fixture, monkeypatch):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    assert search(manager, database, vectors[0]) is None
    ready(manager)
    try:
        assert manager.status()["provisional"] is True
        assert manager.status()["qualityCertified"] is False
        with monkeypatch.context() as patcher:
            patcher.setattr(candidate_index, "_vector_digest", lambda *args, **kwargs: pytest.fail("foreground full hash"))
            patcher.setattr(candidate_index.CandidateIndex, "build", lambda *args, **kwargs: pytest.fail("foreground build"))
            found = search(manager, database, vectors[0])
        assert found[0][0] == 1
        for identifier, score in found:
            assert score == pytest.approx(float(vectors[identifier - 1] @ vectors[0]), abs=1e-6)
        assert all(identifier in {2, 3} for identifier, _ in search(manager, database, vectors[0], {2, 3}))
    finally:
        assert manager.close(3)
    with monkeypatch.context() as patcher:
        patcher.setattr(candidate_index.CandidateIndex, "build", lambda *args, **kwargs: pytest.fail("must reopen sealed artifact"))
        reopened = api.AnnPreview(database, root, SearchPriority())
        try:
            ready(reopened)
            assert search(reopened, database, vectors[0]) == found
        finally:
            assert reopened.close(3)


def test_refresh_detects_missing_ready_artifact(fixture):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        (manager._view[1][0].index.path / 'manifest.json').unlink()
        manager.refresh()
        deadline = time.monotonic() + 2
        while manager.status()['state'] != 'unavailable' and time.monotonic() < deadline:
            time.sleep(.01)
        assert manager.status()['state'] == 'unavailable'
    finally:
        assert manager.close(3)


@pytest.mark.parametrize("mutation", ["mapping", "file", "model", "remove", "scope"])
def test_mutation_never_serves_old_ready_view(fixture, mutation):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        with closing(sqlite3.connect(database)) as writer, writer:
            if mutation == "mapping":
                writer.execute("DELETE FROM vector_rows WHERE file_id=1")
            elif mutation == "model":
                writer.execute("UPDATE vector_generations SET embedding_space_id='wrong'")
            elif mutation == "remove":
                writer.execute("UPDATE vector_generations SET state='retired'")
            elif mutation == "scope":
                writer.execute("UPDATE audio_files SET available=0 WHERE id=1")
            else:
                with (root / "vectors.bin").open("r+b") as stream:
                    stream.write(b"\0\0\0\0")
        assert search(manager, database, vectors[0]) is None
    finally:
        assert manager.close(3)


def test_priority_nonblocking_coalescing_and_close(fixture):
    api, database, root, vectors = fixture
    priority = SearchPriority()
    manager = api.AnnPreview(database, root, priority)
    with priority.foreground():
        started = time.monotonic()
        for _ in range(30):
            manager.refresh()
        assert time.monotonic() - started < 1
        assert search(manager, database, vectors[0]) is None
        assert manager.close(3)
    assert manager.status()["state"] == "closed"
    manager.start()
    assert search(manager, database, vectors[0]) is None


def test_refresh_does_not_start_and_limit4096_is_supported(fixture):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.refresh()
    assert manager._thread is None and manager.status()['state'] == 'idle'
    ready(manager)
    try:
        assert len(search(manager, database, vectors[0], limit=4096)) == 48
        assert search(manager, database, vectors[0], limit=4097) is None
        with closing(sqlite3.connect(database)) as connection:
            assert manager.search(connection, vectors[0], {1}) is None
        with closing(sqlite3.connect(':memory:')) as connection:
            connection.execute('BEGIN')
            assert manager.search(connection, vectors[0], {1}) is None
    finally:
        assert manager.close(3)


def add_generation(database, root, name, vectors, identifiers):
    path = root / (name + '.bin')
    vectors.tofile(path)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,created_at) VALUES(?,'library',?,512,'active',?,?,'now')", (name, SPACE, len(vectors), str(path)))
        connection.executemany('INSERT INTO vector_rows VALUES(?,?,?)', [(name, position, identifier) for position, identifier in enumerate(identifiers)])


def wait_refreshed(manager, previous):
    manager.refresh()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if manager._view is not None and manager._view is not previous and manager.status()['state'] == 'ready':
            return
        time.sleep(.01)
    pytest.fail(str(manager.status()))


def test_added_small_delta_and_global_candidate_budget(fixture, monkeypatch):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        previous = manager._view
        add_generation(database, root, 'delta', vectors[:3], [46, 47, 48])
        add_generation(database, root, 'second', vectors, list(range(1, 49)))
        assert search(manager, database, vectors[0]) is None
        wait_refreshed(manager, previous)
        calls = []
        original = candidate_index.CandidateIndex.preview
        def measured(self, *args, **kwargs):
            calls.append(kwargs['candidate_count'])
            return original(self, *args, **kwargs)
        monkeypatch.setattr(candidate_index.CandidateIndex, 'preview', measured)
        found = search(manager, database, vectors[0], limit=4096)
        assert dict(found)[46] == pytest.approx(1.0, abs=1e-6)
        assert len(calls) == 2 and sum(calls) + 3 == 4096 and max(calls) <= 4096
        assert sum(len(entry.mapping.positions) for entry in manager._view[1] if entry.index is None) == 3
    finally:
        assert manager.close(3)


@pytest.mark.parametrize('failure', ['corrupt', 'missing', 'backend'])
def test_optional_failures_never_escape(fixture, monkeypatch, failure):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        index = manager._view[1][0].index
        if failure == 'corrupt':
            (index.path / 'rows.npy').write_bytes(b'broken')
        elif failure == 'missing':
            (index.path / 'manifest.json').unlink()
        else:
            def broken(*args, **kwargs):
                raise RuntimeError('native failure')
            monkeypatch.setattr(index._backend, 'search', broken)
        assert search(manager, database, vectors[0]) is None
    finally:
        assert manager.close(3)
    if failure != 'backend':
        reopened = api.AnnPreview(database, root, SearchPriority())
        reopened.start()
        deadline = time.monotonic() + 8
        while reopened.status()['state'] not in ('ready', 'unavailable') and time.monotonic() < deadline:
            time.sleep(.01)
        assert reopened.status()['state'] == 'unavailable'
        assert search(reopened, database, vectors[0]) is None
        assert reopened.close(3)


def test_missing_backend_and_cancelled_request(fixture, monkeypatch):
    from sfx_model_kit.request_context import RequestContext, RequestCancelled, request_context
    api, database, root, vectors = fixture
    def missing():
        raise candidate_index.CandidateUnavailable('backend_unavailable')
    monkeypatch.setattr(candidate_index, '_usearch_factory', missing)
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.start()
    deadline = time.monotonic() + 8
    while manager.status()['state'] not in ('ready', 'unavailable') and time.monotonic() < deadline:
        time.sleep(.01)
    assert manager.status()['state'] == 'unavailable'
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        search(manager, database, vectors[0])
    assert manager.close(3)


def test_close_during_native_chunk_is_bounded_and_never_publishes(fixture, monkeypatch):
    api, database, root, vectors = fixture
    entered, release = threading.Event(), threading.Event()
    original = FakeIndex.add
    def blocked(self, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(FakeIndex, 'add', blocked)
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.start()
    try:
        assert entered.wait(3)
        started = time.monotonic()
        assert manager.close(.01) is False
        assert time.monotonic() - started < .5
    finally:
        release.set()
        assert manager.close(3)
    assert manager._view is None and manager.status()['state'] == 'closed'
    assert not list(manager.path.glob('*/manifest.json'))


def test_replaced_matrix_with_restored_mtime_refreshes_small_delta(fixture, monkeypatch):
    import os
    api, database, root, vectors = fixture
    monkeypatch.setattr(api, 'MAX_DELTA_ROWS', 4096)
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        previous = manager._view
        matrix = root / 'vectors.bin'
        before = matrix.stat()
        changed = vectors.copy()
        changed[0] = -vectors[0]
        replacement = root / 'replacement.bin'
        changed.tofile(replacement)
        replacement.replace(matrix)
        os.utime(matrix, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert search(manager, database, vectors[0]) is None
        wait_refreshed(manager, previous)
        assert dict(search(manager, database, vectors[0], limit=4096))[1] == pytest.approx(-1.0, abs=1e-6)
    finally:
        assert manager.close(3)


def test_mapping_change_during_build_cannot_publish_stale_view(fixture, monkeypatch):
    api, database, root, vectors = fixture
    original = FakeIndex.add
    changed = []
    def mutate(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if not changed:
            with closing(sqlite3.connect(database)) as writer, writer:
                writer.execute('DELETE FROM vector_rows WHERE file_id=1')
            changed.append(True)
        return result
    monkeypatch.setattr(FakeIndex, 'add', mutate)
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and manager.status()['state'] != 'ready':
        assert manager._view is None
        time.sleep(.01)
    try:
        assert manager.status()['state'] == 'ready'
        assert 1 not in dict(search(manager, database, vectors[0], limit=4096))
    finally:
        assert manager.close(3)


def test_foreground_cancel_and_file_change_during_native_search(fixture, monkeypatch):
    from sfx_model_kit.request_context import RequestContext, RequestCancelled, request_context
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    index = manager._view[1][0].index
    original = index._backend.search
    context = RequestContext()
    def cancel(*args, **kwargs):
        context.cancel()
        return original(*args, **kwargs)
    try:
        monkeypatch.setattr(index._backend, 'search', cancel)
        with request_context(context), pytest.raises(RequestCancelled):
            search(manager, database, vectors[0])
        def mutate(*args, **kwargs):
            with (root / 'vectors.bin').open('r+b') as stream:
                stream.write(b'\0\0\0\0')
            return original(*args, **kwargs)
        monkeypatch.setattr(index._backend, 'search', mutate)
        assert search(manager, database, vectors[0]) is None
    finally:
        assert manager.close(3)


def test_untrusted_mapping_trigger_and_replaced_database_rejected(fixture):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        with closing(sqlite3.connect(database)) as writer, writer:
            trigger = writer.execute("SELECT name FROM sqlite_schema WHERE type='trigger' AND tbl_name='vector_rows' LIMIT 1").fetchone()[0]
            writer.execute('DROP TRIGGER ' + trigger)
        assert search(manager, database, vectors[0]) is None
        replacement = root / 'replacement.sqlite3'
        with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(replacement)) as target:
            source.backup(target)
        replacement.replace(database)
        assert search(manager, database, vectors[0]) is None
    finally:
        assert manager.close(3)


def test_excess_small_generations_are_indexed_not_full_scanned(fixture):
    api, database, root, vectors = fixture
    for number in range(3):
        add_generation(database, root, 'delta' + str(number), vectors[:3], [46, 47, 48])
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        assert sum(len(entry.mapping.positions) for entry in manager._view[1] if entry.index is None) <= api.MAX_DELTA_ROWS
        assert sum(entry.index is not None for entry in manager._view[1]) == 3
        assert search(manager, database, vectors[0], limit=4096) is not None
    finally:
        assert manager.close(3)


def test_requested_limit_bounds_total_candidate_work_including_delta(fixture, monkeypatch):
    api, database, root, vectors = fixture
    add_generation(database, root, 'delta', vectors[:3], [46, 47, 48])
    add_generation(database, root, 'second', vectors, list(range(1, 49)))
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    calls = []
    original = candidate_index.CandidateIndex.preview
    def measured(self, *args, **kwargs):
        calls.append(kwargs['candidate_count'])
        return original(self, *args, **kwargs)
    monkeypatch.setattr(candidate_index.CandidateIndex, 'preview', measured)
    try:
        assert search(manager, database, vectors[0], limit=1024) is not None
        assert sum(calls) + 3 == 1024
        calls.clear()
        assert search(manager, database, vectors[0], limit=4) is None
        assert calls == []
        assert search(manager, database, vectors[0], limit=2) is None
        assert calls == []
    finally:
        assert manager.close(3)


def wait_unavailable(manager):
    manager.start()
    deadline = time.monotonic() + 8
    while manager.status()['state'] not in ('ready', 'unavailable') and time.monotonic() < deadline:
        time.sleep(.01)
    assert manager.status()['state'] == 'unavailable', manager.status()


def test_quota_refuses_new_build_without_deleting_old_files(fixture, monkeypatch):
    api, database, root, vectors = fixture
    monkeypatch.setattr(api, 'MAX_ARTIFACT_BYTES', 1024)
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.path.mkdir(parents=True)
    old = manager.path / 'old-artifact'
    old.write_bytes(b'keep-me' * 200)
    monkeypatch.setattr(candidate_index.CandidateIndex, 'build', lambda *args, **kwargs: pytest.fail('quota exceeded before native build'))
    try:
        wait_unavailable(manager)
        assert manager.status()['reason'] == 'artifact_quota'
        assert old.read_bytes() == b'keep-me' * 200
        assert search(manager, database, vectors[0]) is None
    finally:
        assert manager.close(3)


def test_build_estimate_is_reserved_but_overquota_existing_artifact_reopens(fixture, monkeypatch):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    with monkeypatch.context() as patcher:
        patcher.setattr(api, 'MAX_ARTIFACT_BYTES', 1024)
        try:
            wait_unavailable(manager)
            assert manager.status()['reason'] == 'artifact_quota'
            assert not list(manager.path.glob('*/manifest.json'))
        finally:
            assert manager.close(3)
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    assert manager.close(3)
    monkeypatch.setattr(api, 'MAX_ARTIFACT_BYTES', 1)
    reopened = api.AnnPreview(database, root, SearchPriority())
    monkeypatch.setattr(candidate_index.CandidateIndex, 'build', lambda *args, **kwargs: pytest.fail('must reopen, not build'))
    try:
        ready(reopened)
        assert search(reopened, database, vectors[0]) is not None
    finally:
        assert reopened.close(3)


def test_quota_inventory_failure_is_closed_and_foreground_never_scans(fixture, monkeypatch):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    def denied():
        raise PermissionError('denied inventory')
    with monkeypatch.context() as patcher:
        patcher.setattr(manager, '_artifact_usage', denied)
        try:
            wait_unavailable(manager)
            assert not list(manager.path.glob('*/manifest.json'))
        finally:
            assert manager.close(3)
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        monkeypatch.setattr(manager, '_artifact_usage', lambda: pytest.fail('foreground directory traversal'))
        assert search(manager, database, vectors[0]) is not None
    finally:
        assert manager.close(3)


def test_existing_build_reservation_fails_closed_without_removal(fixture):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    manager.path.mkdir(parents=True)
    marker = manager.path / '.build-lock'
    marker.write_bytes(b'other builder')
    try:
        wait_unavailable(manager)
        assert manager.status()['reason'] == 'artifact_build_busy'
        assert marker.read_bytes() == b'other builder'
        assert not list(manager.path.glob('*/manifest.json'))
    finally:
        assert manager.close(3)


def test_1536_row_generation_is_indexed_for_default_1024_budget(fixture, monkeypatch):
    api, database, root, vectors = fixture
    monkeypatch.setattr(api, 'MAX_DELTA_ROWS', 4096)
    expanded = np.tile(vectors, (32, 1))
    with closing(sqlite3.connect(database)) as connection, connection:
        for identifier in range(49, 1537):
            add_file(connection, identifier)
    add_generation(database, root, 'delta1536', expanded, list(range(1, 1537)))
    manager = api.AnnPreview(database, root, SearchPriority())
    ready(manager)
    try:
        assert api.DEFAULT_PREVIEW_BUDGET == 1024
        assert sum(len(entry.mapping.positions) for entry in manager._view[1] if entry.index is None) <= 512
        assert search(manager, database, vectors[0], set(range(1, 1537)), limit=1024) is not None
    finally:
        assert manager.close(3)


def test_missing_backend_checks_before_load_hash_and_refresh_backs_off(fixture, monkeypatch):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    calls = []
    def missing():
        calls.append(True)
        raise candidate_index.CandidateUnavailable('backend_unavailable')
    monkeypatch.setattr(candidate_index, '_usearch_factory', missing)
    monkeypatch.setattr(candidate_index, '_vector_digest', lambda *args, **kwargs: pytest.fail('missing backend full hash'))
    monkeypatch.setattr(manager._cache, '_load', lambda *args, **kwargs: pytest.fail('missing backend large load'))
    monkeypatch.setattr(manager, '_load_mapping', lambda *args, **kwargs: pytest.fail('missing backend mapping load'))
    try:
        wait_unavailable(manager)
        assert calls == [True]
        for _ in range(100):
            manager.refresh()
        time.sleep(.1)
        assert calls == [True]
        assert manager.status()['state'] == 'unavailable'
        manager._retry_after = 0
        manager.refresh()
        deadline = time.monotonic() + 3
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        assert calls == [True, True]
    finally:
        assert manager.close(3)


def test_mapping_loader_fetches_bounded_chunks_and_yields_to_priority(fixture):
    api, database, root, vectors = fixture
    priority = SearchPriority()
    manager = api.AnnPreview(database, root, priority)
    fetched, release, finished = threading.Event(), threading.Event(), threading.Event()
    batches, errors = [], []
    class Cursor:
        def fetchmany(self, size):
            assert size == 4096
            batches.append(size)
            if len(batches) == 1:
                fetched.set()
                assert release.wait(3)
                return [(position, position + 1) for position in range(4096)]
            return []
        def fetchall(self):
            pytest.fail('unbounded mapping fetch')
        def close(self):
            pass
    class Connection:
        def execute(self, *args):
            return Cursor()
    matrix = root / 'chunked.bin'
    np.zeros((4096, 512), dtype=np.float32).tofile(matrix)
    generation = dict(id='chunked', row_count=4096, matrix_path=str(matrix))
    def load():
        try:
            manager._load_mapping(Connection(), generation, ('chunked',))
        except Exception as error:
            errors.append(error)
        finally:
            finished.set()
    worker = threading.Thread(target=load)
    worker.start()
    try:
        assert fetched.wait(3)
        with priority.foreground():
            release.set()
            assert not finished.wait(.1)
            assert len(batches) == 1
            manager.close(.1)
            assert finished.wait(3)
        assert errors and str(errors[0]) == 'closed'
        assert len(batches) == 1
    finally:
        release.set()
        manager.close(3)
        worker.join(3)


def test_mapping_loader_checks_cross_chunk_uniqueness_without_full_load(fixture):
    api, database, root, vectors = fixture
    manager = api.AnnPreview(database, root, SearchPriority())
    batches = []
    class Cursor:
        def fetchmany(self, size):
            assert size == 4096
            batches.append(size)
            if len(batches) == 1:
                return [(position, position + 1) for position in range(4096)]
            return [(4096, 1)]
        def close(self):
            pass
    class Connection:
        def execute(self, *args):
            return Cursor()
    try:
        with pytest.raises(candidate_index.CandidateUnavailable, match='invalid_mapping'):
            manager._load_mapping(Connection(), dict(id='duplicate', row_count=4097,
                                  matrix_path='must-not-open'), ('duplicate',))
        assert batches == [4096, 4096]
        assert not manager._cache.mappings
    finally:
        assert manager.close(3)

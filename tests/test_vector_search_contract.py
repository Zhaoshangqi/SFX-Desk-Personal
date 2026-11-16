import sqlite3
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit.vector_search import VectorSearchCache


@pytest.fixture
def catalog(tmp_path):
    root = Path(__file__).resolve().parents[1]
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript((root / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    connection.executescript((root / "src/sfx_model_kit/desktop_schema.sql").read_text())
    connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('library','Test','E:/fixture','now','now')")
    connection.executemany(
        "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,'library',?,?,?,'wav','E:/fixture',1,1,'now')",
        [(file_id, f"E:/fixture/{file_id}.wav", f"{file_id}.wav", str(file_id)) for file_id in range(1, 9)],
    )
    generator = np.random.default_rng(31)
    for index, members in enumerate(([7, 2, 5, 1], [6, 1, 4, 8])):
        matrix = generator.normal(size=(4, 512)).astype("<f4")
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        matrix[2] = matrix[0]
        path = tmp_path / f"{index}.bin"
        matrix.tofile(path)
        connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,created_at) VALUES(?,'library','clap-lora-v3',512,'active',4,?,'now')", (str(index), str(path)))
        connection.executemany("INSERT INTO vector_rows VALUES(?,?,?)", [(str(index), position, file_id) for position, file_id in enumerate(members)])
    connection.commit()
    yield connection
    connection.close()


def legacy_search(connection, embedding, allowed, limit):
    scored = []
    for generation in connection.execute("SELECT * FROM vector_generations WHERE state='active'"):
        matrix = np.fromfile(generation["matrix_path"], dtype="<f4").reshape(-1, 512)
        rows = connection.execute("SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index", (generation["id"],)).fetchall()
        relevant = [(row[0], row[1]) for row in rows if row[1] in allowed]
        if not relevant:
            continue
        scores = matrix @ embedding.reshape(512)
        selected_scores = scores[np.array([row[0] for row in relevant], dtype=np.int64)]
        order = np.argsort(-selected_scores, kind="stable")[:limit]
        scored.extend((relevant[int(index)][1], float(selected_scores[index])) for index in order)
    unique = {}
    for file_id, score in scored:
        unique[file_id] = max(unique.get(file_id, -1), score)
    return sorted(unique.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


def test_scope_membership_is_not_rebuilt_for_each_fragment(catalog, monkeypatch):
    embedding = np.ones(512, dtype=np.float32)
    expected = legacy_search(catalog, embedding, {1, 2, 7}, 8)

    def unexpected_isin(*args, **kwargs):
        pytest.fail("Do not rebuild a full allowed-ID lookup for each fragment")

    monkeypatch.setattr(np, "isin", unexpected_isin)
    assert VectorSearchCache().search(catalog, embedding, {1, 2, 7}, 8) == expected


def test_small_fragments_do_not_retain_memory_mapped_handles(catalog, monkeypatch):
    def unexpected_memmap(*args, **kwargs):
        pytest.fail("Small fragments should use bounded in-memory arrays")

    monkeypatch.setattr(np, "memmap", unexpected_memmap)
    cache = VectorSearchCache()
    assert cache.search(catalog, np.ones(512, dtype=np.float32), set(range(1, 9)), 8)
    assert all(not matrix.flags.writeable for matrix in cache.matrices.values())


@pytest.mark.parametrize("budget", [0, 8192])
def test_small_matrix_cache_has_explicit_byte_budget(catalog, budget):
    cache = VectorSearchCache(max_matrix_bytes=budget)
    for attempt in range(2):
        cache.search(catalog, np.ones(512, dtype=np.float32), set(range(1, 9)), 8)
        assert cache.cached_matrix_bytes <= budget
        assert cache.cached_mapping_bytes == sum(mapping.nbytes for mapping in cache.mappings.values())
    cache.clear()
    assert cache.cached_matrix_bytes == cache.cached_mapping_bytes == 0


def test_cached_small_matrix_reloads_same_path_after_file_change(catalog):
    import os

    cache = VectorSearchCache()
    embedding = np.ones(512, dtype=np.float32)
    allowed = set(range(1, 9))
    cache.search(catalog, embedding, allowed, 8)
    path = Path(catalog.execute("SELECT matrix_path FROM vector_generations WHERE id='0'").fetchone()[0])
    stamp = path.stat()
    matrix = np.fromfile(path, dtype="<f4").reshape(-1, 512)
    matrix[::-1].copy().tofile(path)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1000000000))
    assert cache.search(catalog, embedding, allowed, 8) == legacy_search(catalog, embedding, allowed, 8)


def test_workspace_search_never_opens_unrelated_vector_files(catalog, monkeypatch):
    cache = VectorSearchCache()
    original = cache._load
    loaded = []

    def load(connection, generation):
        loaded.append(generation["id"])
        assert generation["id"] == "0", "Unrelated workspace vector file was opened"
        return original(connection, generation)

    monkeypatch.setattr(cache, "_load", load)
    embedding = np.ones(512, dtype=np.float32)
    expected = legacy_search(catalog, embedding, {2, 7}, 8)
    assert cache.search(catalog, embedding, {2, 7}, 8) == expected
    assert loaded == ["0"]


def test_empty_scope_never_opens_vector_files(catalog, monkeypatch):
    cache = VectorSearchCache()

    def load(*args):
        pytest.fail("Empty scope must not load vectors")

    monkeypatch.setattr(cache, "_load", load)
    assert cache.search(catalog, np.ones(512, dtype=np.float32), set(), 8) == []


def test_cancel_during_generation_load_stops_before_next_generation(catalog, monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context

    cache = VectorSearchCache()
    context = RequestContext()
    loaded = []
    original = cache._load

    def load(connection, generation):
        loaded.append(generation["id"])
        result = original(connection, generation)
        context.cancel()
        return result

    monkeypatch.setattr(cache, "_load", load)
    with request_context(context), pytest.raises(RequestCancelled):
        cache.search(catalog, np.ones(512, dtype=np.float32), set(range(1, 9)), 8)
    assert loaded == ["0"]


@pytest.mark.parametrize("allowed", [set(range(1, 9)), {1, 2, 7}, set(), {2000000000000}])
@pytest.mark.parametrize("limit", [0, 1, 3, 8])
@pytest.mark.parametrize("generations", [1, 2])
def test_complete_and_bounded_multi_generation_ranking_matches_legacy(catalog, allowed, limit, generations):
    if generations == 1:
        catalog.execute("UPDATE vector_generations SET state='retired' WHERE id='1'")
    cache = VectorSearchCache()
    embedding = np.ones(512, dtype=np.float32) / np.sqrt(np.float32(512))
    expected = legacy_search(catalog, embedding, allowed, limit)
    assert cache.search(catalog, embedding, allowed, limit) == expected
    assert cache.search(catalog, embedding, allowed, limit) == expected


def test_single_generation_uses_array_sort_without_python_pair_sort(catalog, monkeypatch):
    from sfx_model_kit import vector_search

    catalog.execute("UPDATE vector_generations SET state='retired' WHERE id='1'")
    embedding = np.ones(512, dtype=np.float32)
    expected = legacy_search(catalog, embedding, set(range(1, 9)), 8)

    def unexpected_sort(*arguments, **options):
        pytest.fail("One generation has unique IDs and must not sort Python pairs")

    monkeypatch.setattr(vector_search, "sorted", unexpected_sort, raising=False)
    assert VectorSearchCache().search(catalog, embedding, set(range(1, 9)), 8) == expected


@pytest.mark.parametrize("count,capacity", [(1, 1024), (10, 64), (0, 1024), (10, 1)])
def test_mapping_memory_and_generation_handles_are_bounded(catalog, count, capacity):
    cache = VectorSearchCache(max_generations=count, max_mapping_bytes=capacity)
    embedding = np.ones(512, dtype=np.float32)
    expected = legacy_search(catalog, embedding, set(range(1, 9)), 8)
    for attempt in range(3):
        assert cache.search(catalog, embedding, set(range(1, 9)), 8) == expected
        assert len(cache.matrices) == len(cache.mappings) <= count
        assert sum(mapping.nbytes for mapping in cache.mappings.values()) <= capacity
    cache.clear()
    assert not cache.matrices and not cache.mappings


def test_rollback_and_unrelated_writes_do_not_change_mapping_revision(catalog):
    before = [tuple(row) for row in catalog.execute("SELECT * FROM vector_mapping_revisions ORDER BY generation_id")]
    catalog.execute("DELETE FROM vector_rows WHERE generation_id='0'")
    catalog.rollback()
    catalog.execute("INSERT INTO favorites(file_id) VALUES(1)")
    catalog.commit()
    assert [tuple(row) for row in catalog.execute("SELECT * FROM vector_mapping_revisions ORDER BY generation_id")] == before


def test_deleted_files_invalidate_cached_mapping_through_foreign_key(catalog):
    cache = VectorSearchCache()
    embedding = np.ones(512, dtype=np.float32)
    cache.search(catalog, embedding, set(range(1, 9)), 8)
    catalog.execute("DELETE FROM audio_files WHERE id=1")
    catalog.commit()
    assert 1 not in dict(cache.search(catalog, embedding, set(range(1, 9)), 8))


def test_library_deletion_cleans_revision_rows_without_foreign_key_failure(catalog):
    catalog.execute("DELETE FROM libraries")
    catalog.commit()
    assert not catalog.execute("SELECT * FROM vector_mapping_revisions").fetchall()
    assert not catalog.execute("PRAGMA foreign_key_check").fetchall()

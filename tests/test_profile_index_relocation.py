import json
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess

import numpy as np
import pytest

from sfx_model_kit import desktop_store as store
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.vector_search import VectorSearchCache


@pytest.fixture
def profile(tmp_path):
    assert tmp_path.drive.lower() == "e:"
    root = tmp_path / "original 包" / "data"
    root.mkdir(parents=True)
    database = root / "app.sqlite3"
    schema = Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
    with store.connect(database) as connection:
        connection.executescript(schema.read_text())
    store.initialize(database)
    sources = tmp_path / "source audio"
    sources.mkdir()
    with store.connect(database) as connection:
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES(?,?,?,?,?)",
                           ("library-a", "Synthetic", str(sources), store.now(), store.now()))
        for name in ("first.wav", "second.wav"):
            source = sources / name
            source.write_bytes(b"synthetic source audio")
            connection.execute("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                               ("library-a", str(source), name, source.stem, ".wav", str(sources), source.stat().st_size,
                                source.stat().st_mtime_ns, store.now()))
        generation = root / "libraries/library-a/generations/generation-a"
        generation.mkdir(parents=True)
        matrix = np.zeros((2, store.DIMENSION), dtype="<f4")
        matrix[0, 0] = matrix[1, 1] = 1
        matrix.tofile(generation / "vectors.bin")
        (generation / "local_ids.json").write_text("[1, 2]", encoding="utf-8")
        (generation / "manifest.json").write_text(json.dumps({"embeddingSpaceId": store.SPACE,
            "dimension": store.DIMENSION, "rowCount": 2}), encoding="utf-8")
        connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                           ("generation-a", "library-a", store.SPACE, store.DIMENSION, "active", 2,
                            str(generation / "vectors.bin"), str(generation / "local_ids.json"), store.now()))
        connection.executemany("INSERT INTO vector_rows VALUES('generation-a',?,?)", [(0, 1), (1, 2)])
    for directory in ("imports", "exports"):
        target = root / directory / "source-reference.json"
        target.parent.mkdir()
        target.write_text(json.dumps({"source": str(sources), "originalRoot": str(root)}), encoding="utf-8")
    return root


@pytest.fixture
def relocated(profile, tmp_path):
    destination = tmp_path / "new 包 with spaces" / "data"
    shutil.copytree(profile, destination)
    return destination


def generation_paths(root):
    with store.connect(root / "app.sqlite3") as connection:
        return tuple(connection.execute("SELECT matrix_path,ids_path FROM vector_generations").fetchone())


def canonical(root):
    return root / "libraries/library-a/generations/generation-a"


def rebase(root):
    operation = getattr(store, "rebase_managed_generations", None)
    assert callable(operation), "Managed generation relocation is not implemented"
    return operation(root / "app.sqlite3", root)


@pytest.mark.parametrize("old_exists", [True, False], ids=["copy", "move"])
def test_startup_queries_own_generation_without_changing_sources(profile, relocated, tmp_path, old_exists):
    original_files = {path.relative_to(profile): path.read_bytes() for path in profile.rglob("*") if path.is_file()}
    sources = tmp_path / "source audio"
    source_files = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources.iterdir()}
    old_snapshot = profile
    if not old_exists:
        old_snapshot = profile.with_name("closed old profile")
        assert old_snapshot.resolve().is_relative_to(tmp_path.resolve())
        profile.rename(old_snapshot)
    service = DesktopService(relocated, tmp_path / "unused-models")
    try:
        assert generation_paths(relocated) == (str(canonical(relocated) / "vectors.bin"), str(canonical(relocated) / "local_ids.json"))
        with store.connect(service.database) as connection:
            query = np.eye(1, store.DIMENSION, dtype=np.float32)[0]
            assert service.vector_cache.search(connection, query, {1, 2}, 2) == [(1, 1.0), (2, 0.0)]
            assert connection.execute("SELECT root_path FROM libraries").fetchone()[0] == str(sources)
            assert {row[0] for row in connection.execute("SELECT path FROM audio_files")} == {str(path) for path in source_files}
        assert Path(service.vector_cache.matrices["generation-a"].filename) == canonical(relocated) / "vectors.bin"
    finally:
        service.close()
    assert original_files == {path.relative_to(old_snapshot): path.read_bytes() for path in old_snapshot.rglob("*") if path.is_file()}
    assert source_files == {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources.iterdir()}
    for directory in ("imports", "exports"):
        assert (relocated / directory / "source-reference.json").read_bytes() == original_files[Path(directory) / "source-reference.json"]


def test_relocation_runs_before_vector_cache_initialization(relocated, tmp_path, monkeypatch):
    from sfx_model_kit import desktop_service

    def cache_after_rebase():
        assert generation_paths(relocated)[0] == str(canonical(relocated) / "vectors.bin")
        return VectorSearchCache()

    monkeypatch.setattr(desktop_service, "VectorSearchCache", cache_after_rebase)
    service = DesktopService(relocated, tmp_path / "unused-models")
    service.close()


def test_current_paths_skip_file_and_json_validation(profile, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Canonical generations must not inspect files or JSON on startup")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", forbidden)
        patch.setattr(Path, "lstat", forbidden)
        patch.setattr(Path, "read_text", forbidden)
        patch.setattr(store, "digest", forbidden)
        assert rebase(profile) == 0


@pytest.mark.parametrize("field", ["id", "library_id"])
@pytest.mark.parametrize("name", ["..", "../outside", "nested/name", "nested\\name", "C:escape", "CON", "trailing."])
def test_malformed_identifiers_remain_untouched(relocated, field, name):
    with closing(sqlite3.connect(relocated / "app.sqlite3")) as connection, connection:
        connection.execute(f"UPDATE vector_generations SET {field}=?", (name,))
    before = generation_paths(relocated)

    assert rebase(relocated) == 0
    assert generation_paths(relocated) == before


@pytest.mark.parametrize("layout", ["relative", "foreign_name", "different_root", "wrong_library", "traversal", "missing_path"])
def test_foreign_layouts_remain_untouched(profile, relocated, layout):
    matrix, ids = generation_paths(relocated)
    if layout == "relative":
        matrix = "libraries/library-a/generations/generation-a/vectors.bin"
    elif layout == "foreign_name":
        matrix = str(Path(matrix).with_name("external.bin"))
    elif layout == "different_root":
        ids = str(canonical(relocated) / "local_ids.json")
    elif layout == "wrong_library":
        matrix = matrix.replace("library-a", "foreign-library")
    elif layout == "traversal":
        matrix = str(profile) + "/outside/../libraries/library-a/generations/generation-a/vectors.bin"
    else:
        matrix = None
    with store.connect(relocated / "app.sqlite3") as connection:
        connection.execute("UPDATE vector_generations SET matrix_path=?,ids_path=?", (matrix, ids))

    assert rebase(relocated) == 0
    assert generation_paths(relocated) == (matrix, ids)


@pytest.mark.parametrize("damage", ["missing_matrix", "short_matrix", "missing_ids", "invalid_ids", "short_ids", "duplicate_ids",
                                   "boolean_ids", "reordered_ids", "missing_manifest", "invalid_manifest", "wrong_manifest", "wrong_generation", "bad_mapping"])
def test_invalid_local_candidates_fail_without_rewriting_or_old_fallback(relocated, damage):
    directory = canonical(relocated)
    if damage.startswith("missing_"):
        name = {"missing_matrix": "vectors.bin", "missing_ids": "local_ids.json", "missing_manifest": "manifest.json"}[damage]
        (directory / name).unlink()
    elif damage == "short_matrix":
        (directory / "vectors.bin").write_bytes(b"broken")
    elif damage in {"invalid_ids", "short_ids", "duplicate_ids", "boolean_ids", "reordered_ids"}:
        (directory / "local_ids.json").write_text({"invalid_ids": "{", "short_ids": "[1]", "duplicate_ids": "[1,1]",
                                                   "boolean_ids": "[true,2]", "reordered_ids": "[2,1]"}[damage])
    elif damage == "invalid_manifest":
        (directory / "manifest.json").write_text("[]")
    elif damage in {"wrong_manifest", "wrong_generation"}:
        manifest = json.loads((directory / "manifest.json").read_text())
        manifest.update({"rowCount": 3} if damage == "wrong_manifest" else {"id": "foreign-generation"})
        (directory / "manifest.json").write_text(json.dumps(manifest))
    else:
        with store.connect(relocated / "app.sqlite3") as connection:
            connection.execute("UPDATE vector_rows SET row_index=2 WHERE row_index=1")
    before = generation_paths(relocated)

    with pytest.raises(ValueError, match="Cannot relocate managed vector generation"):
        rebase(relocated)

    assert generation_paths(relocated) == before


def test_sparse_mapping_and_import_manifest_are_supported(relocated):
    directory = canonical(relocated)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest.update(id="generation-a", encoderVersion=store.ENCODER, sourceChecksums={"vectors.bin": "not consulted"})
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with store.connect(relocated / "app.sqlite3") as connection:
        connection.execute("DELETE FROM vector_rows WHERE row_index=1")

    assert rebase(relocated) == 1
    assert rebase(relocated) == 0


def test_junction_target_is_rejected_without_rewriting(relocated, tmp_path):
    directory = canonical(relocated)
    target = tmp_path / "foreign generation"
    assert target.resolve().is_relative_to(tmp_path.resolve())
    directory.rename(target)
    result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(directory), str(target)], capture_output=True)
    assert result.returncode == 0, result.stderr
    before = generation_paths(relocated)
    try:
        with pytest.raises(ValueError, match="Cannot relocate managed vector generation"):
            rebase(relocated)
        assert generation_paths(relocated) == before
    finally:
        directory.rmdir()

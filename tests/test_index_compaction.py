import json
from pathlib import Path
import sqlite3

import numpy as np
import pytest

from test_vector_search_contract import catalog
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.vector_search import VectorSearchCache


@pytest.fixture
def store(catalog, tmp_path):
    catalog.execute("DELETE FROM vector_rows WHERE generation_id='1' AND file_id=1")
    catalog.commit()
    database = tmp_path / "app.sqlite3"
    with sqlite3.connect(database) as target:
        catalog.backup(target)
    return database, tmp_path


def scores(database):
    with connect(database) as connection:
        return dict(VectorSearchCache().search(connection, np.ones(512, dtype=np.float32), set(range(1, 9)), 8))


def test_compaction_preserves_vectors_and_retains_old_generation_files(store):
    from sfx_model_kit.index_compaction import compact_library

    database, root = store
    before = scores(database)
    result = compact_library(database, root, "library", min_generations=2)
    assert result["state"] == "completed"
    assert result["sourceGenerations"] == 2
    assert result["rows"] == 7
    assert scores(database) == pytest.approx(before, abs=1e-6)
    with connect(database) as connection:
        active = connection.execute("SELECT * FROM vector_generations WHERE state='active'").fetchall()
        assert len(active) == 1
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='retired'").fetchone()[0] == 2
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        merged = np.fromfile(active[0]["matrix_path"], dtype="<f4").reshape(-1, 512)
        for row in connection.execute("SELECT row_index,file_id FROM vector_rows WHERE generation_id=?", (active[0]["id"],)):
            previous = connection.execute("SELECT g.matrix_path,r.row_index FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id WHERE g.state='retired' AND r.file_id=?", (row["file_id"],)).fetchone()
            original = np.fromfile(previous["matrix_path"], dtype="<f4").reshape(-1, 512)
            assert merged[row["row_index"]].tobytes() == original[previous["row_index"]].tobytes()
    assert (root / "0.bin").exists()
    assert compact_library(database, root, "library", min_generations=2)["state"] == "not_needed"


def test_compaction_refuses_changed_snapshot_before_publication(store):
    from sfx_model_kit.index_compaction import compact_library

    database, root = store

    def changed():
        with connect(database) as connection:
            connection.execute("UPDATE vector_rows SET row_index=10 WHERE generation_id='1' AND row_index=0")

    with pytest.raises(ValueError, match="changed"):
        compact_library(database, root, "library", min_generations=2, before_publish=changed)
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 2


def test_compaction_rejects_duplicate_file_ids(catalog, tmp_path):
    from sfx_model_kit.index_compaction import compact_library

    database = tmp_path / "duplicate.sqlite3"
    with sqlite3.connect(database) as target:
        catalog.backup(target)
    with pytest.raises(ValueError, match="duplicate"):
        compact_library(database, tmp_path, "library", min_generations=2)


def test_compaction_respects_row_budget(store):
    from sfx_model_kit.index_compaction import compact_library

    database, root = store
    assert compact_library(database, root, "library", min_generations=2, max_rows=4)["state"] == "not_needed"

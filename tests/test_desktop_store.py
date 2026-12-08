import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit.desktop_store import connect, digest, import_soundseeker, initialize


@pytest.fixture
def fixture_store(tmp_path):
    database = tmp_path / "data" / "app.sqlite3"
    database.parent.mkdir()
    initial = Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
    with sqlite3.connect(database) as connection:
        connection.executescript(initial.read_text())
    initialize(database)
    source = tmp_path / "source"
    source.mkdir()
    columns = "id file_path file_name file_size duration_ms sample_rate channels sm_description ucs_description sm_keywords search_text vendor ixml_vendor library_name cls_ucs_catid derived_ucs_category cls_ucs_category derived_ucs_subcategory cls_ucs_confidence vector_state".split()
    with sqlite3.connect(source / "soundseeker.db") as connection:
        connection.execute("CREATE TABLE audio_files(" + ",".join(columns) + ")")
        for index, name in enumerate(["metal.wav", "wind.wav", "bad.wav"]):
            values = dict.fromkeys(columns)
            values.update(id=f"source-{index}", file_path=f"Z:\\SFX\\{name}", file_name=name, file_size=120,
                          duration_ms=1000, sample_rate=48000, channels=1, vector_state=1 if index < 2 else 0,
                          sm_description="metal door" if index == 0 else "wind", cls_ucs_catid="DOORMetl")
            connection.execute("INSERT INTO audio_files VALUES(" + ",".join("?" for _ in columns) + ")", list(values.values()))
    matrix = np.zeros((2, 512), dtype="<f4")
    matrix[0, 1] = 1
    matrix[1, 0] = 1
    matrix.tofile(source / "vectors.bin")
    (source / "ids.txt").write_text("source-1\nsource-0\n")
    (source / "meta.json").write_text(json.dumps({"vectors_complete": True, "embedding_space_id": "clap-lora-v3",
        "encoder_version": "clap-audio-v2-b1fix", "searchable_count": 2, "count": 3,
        "active_source_path": "Z:\\SFX", "source_path": "\\\\server\\SFX", "display_name": "Test"}))
    return database, source


def test_import_keeps_unsearchable_metadata_and_exact_vector_order(fixture_store):
    database, source = fixture_store
    before = {path.name: digest(path) for path in source.iterdir()}
    result = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert (result["files"], result["vectors"], result["unsearchable"]) == (3, 2, 1)
    with connect(database) as connection:
        rows = connection.execute("SELECT a.file_name FROM vector_rows v JOIN audio_files a ON a.id=v.file_id ORDER BY row_index").fetchall()
        assert [row[0] for row in rows] == ["wind.wav", "metal.wav"]
        assert connection.execute("SELECT count(*) FROM detail_fts WHERE detail_fts MATCH 'door'").fetchone()[0] == 1
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
        connection.execute("INSERT INTO favorites(file_id) VALUES(?)", (file_id,))
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 3
        assert connection.execute("SELECT file_id FROM favorites").fetchone()[0] == file_id
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 1
    assert before == {path.name: digest(path) for path in source.iterdir()}


def test_import_keeps_vector_order_but_quarantines_macos_sidecar(fixture_store):
    database, source = fixture_store
    with sqlite3.connect(source / "soundseeker.db") as connection:
        connection.execute("UPDATE audio_files SET file_path=?,file_name=? WHERE id='source-1'",
                           ("Z:/SFX/__MACOSX/._wind.wav", "._wind.wav"))
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        rows = connection.execute("SELECT a.file_name,a.available FROM vector_rows v "
                                  "JOIN audio_files a ON a.id=v.file_id ORDER BY v.row_index").fetchall()
        assert [tuple(row) for row in rows] == [("._wind.wav", 0), ("metal.wav", 1)]


@pytest.mark.parametrize("damage", ["duplicate_ids", "short_vector", "nan", "wrong_ids", "writing", "space"])
def test_rejects_damaged_or_live_snapshot_without_activation(fixture_store, damage):
    database, source = fixture_store
    if damage == "duplicate_ids":
        (source / "ids.txt").write_text("source-0\nsource-0\n")
    elif damage == "wrong_ids":
        (source / "ids.txt").write_text("source-0\nmissing\n")
    elif damage == "short_vector":
        (source / "vectors.bin").write_bytes(b"x")
    elif damage == "nan":
        np.full((2, 512), np.nan, dtype="<f4").tofile(source / "vectors.bin")
    elif damage == "writing":
        (source / "soundseeker.db-wal").write_bytes(b"active")
    else:
        metadata = json.loads((source / "meta.json").read_text())
        metadata["embedding_space_id"] = "other"
        (source / "meta.json").write_text(json.dumps(metadata))
    with pytest.raises(ValueError):
        import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 0

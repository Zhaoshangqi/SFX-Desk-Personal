import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest

from sfx_model_kit import desktop_store as store
from sfx_model_kit.desktop_store import connect, import_soundseeker
from test_desktop_store import fixture_store
from test_desktop_service import service


def test_reimport_unchanged_source_reuses_generation_without_copy_or_catalog_writes(fixture_store, monkeypatch):
    database, source = fixture_store
    first = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    statements = []
    original = store.connect

    @contextmanager
    def traced(path):
        with original(path) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    def forbidden(*args, **kwargs):
        pytest.fail("Unchanged import must not copy source files again")

    monkeypatch.setattr(store, "connect", traced)
    monkeypatch.setattr(store.shutil, "copyfile", forbidden)
    repeated = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert repeated["reused"] is True and repeated["generationId"] == first["generationId"]
    assert not any(statement.startswith(("INSERT", "UPDATE", "DELETE")) for statement in statements)
    assert len(list((database.parent / "libraries" / first["libraryId"] / "generations").iterdir())) == 1


@pytest.mark.parametrize("damage", ["source", "owned_vector", "mapping", "source_mapping", "catalog_path", "missing_fts"])
def test_changed_or_damaged_import_is_not_treated_as_unchanged(fixture_store, damage):
    database, source = fixture_store
    first = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    generation = database.parent / "libraries" / first["libraryId"] / "generations" / first["generationId"]
    if damage == "source":
        with sqlite3.connect(source / "soundseeker.db") as connection:
            connection.execute("UPDATE audio_files SET sm_description='updated description' WHERE file_name='metal.wav'")
    elif damage == "owned_vector":
        (generation / "vectors.bin").write_bytes(b"damaged")
    elif damage == "source_mapping":
        with connect(database) as connection:
            connection.execute("UPDATE audio_details SET source_id='wrong-source' WHERE source_id='source-1'")
    elif damage == "catalog_path":
        with connect(database) as connection:
            connection.execute("UPDATE audio_files SET path='Z:\\other.wav' WHERE file_name='wind.wav'")
    elif damage == "missing_fts":
        with connect(database) as connection:
            connection.execute("DELETE FROM detail_fts WHERE rowid=(SELECT id FROM audio_files WHERE file_name='wind.wav')")
    else:
        with connect(database) as connection:
            connection.execute("DELETE FROM vector_rows WHERE row_index=1")
    result = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert result["reused"] is False and result["generationId"] != first["generationId"]
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows WHERE generation_id=?", (result["generationId"],)).fetchone()[0] == 2


def test_import_materializes_metadata_in_batches_not_one_file_lookup_per_row(fixture_store, monkeypatch):
    database, source = fixture_store
    statements = []
    original = store.connect

    @contextmanager
    def traced(path):
        with original(path) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(store, "connect", traced)
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert not any(statement.startswith("SELECT file_name,path FROM audio_files WHERE id=") for statement in statements)
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM detail_fts").fetchone()[0] == 3
        assert connection.execute("SELECT count(*) FROM detail_fts WHERE detail_fts MATCH 'door'").fetchone()[0] == 1


def test_facets_translate_labels_without_loading_models_and_health_marks_imported(service, fixture_store, monkeypatch):
    dictionary = service.model_root / "listening_mirror" / "ucs_dictionary.json"
    dictionary.parent.mkdir(parents=True)
    dictionary.write_text(json.dumps({"entries": [{"catid": "DOORMetl", "cat_zh": "门", "sub_zh": "金属"}]}), encoding="utf-8")

    def forbidden(*args, **kwargs):
        pytest.fail("UCS label display must not initialize any model")

    monkeypatch.setattr(service, "models", forbidden)
    category = service.facets()["categories"][0]
    assert category["categoryZh"] == "门" and category["subcategoryZh"] == "金属"
    assert category["catid"] == "DOORMetl" and category["count"] == 3
    with connect(service.database) as connection:
        matrix = Path(connection.execute("SELECT matrix_path FROM vector_generations WHERE state='active'").fetchone()[0])
    meta = json.loads(matrix.with_name("meta.json").read_text(encoding="utf-8"))
    meta["lib_id"] = "synthetic-source-id"
    matrix.with_name("meta.json").write_text(json.dumps(meta), encoding="utf-8")
    imported = service.health()["importedLibraries"]
    assert len(imported) == 1 and imported[0]["sourceLibraryId"] == "synthetic-source-id"
    assert imported[0]["files"] == 3 and imported[0]["vectors"] == 2


@pytest.mark.parametrize("payload", [None, "invalid json", "[]", '{"entries":null}', '{"entries":[{"catid":"AIRBlow","cat_zh":"气体","sub_zh":"吹"}]}'])
def test_category_translation_preserves_identity_and_falls_back_safely(tmp_path, payload):
    from sfx_model_kit.ucs_labels import translated_categories
    dictionary = tmp_path / "listening_mirror" / "ucs_dictionary.json"
    if payload is not None:
        dictionary.parent.mkdir()
        dictionary.write_text(payload, encoding="utf-8")
    category = {"catid": "airblow", "category": "AIR", "subcategory": "BLOW", "count": 17}
    rows = translated_categories([category], tmp_path)
    assert {key: rows[0][key] for key in category} == category
    assert rows[0]["categoryZh"] == ("气体" if payload and "AIRBlow" in payload else "")


def test_changed_import_retires_removed_records_but_preserves_personal_references(fixture_store):
    database, source = fixture_store
    first = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='bad.wav'").fetchone()[0]
        connection.execute("INSERT INTO favorites(file_id) VALUES(?)", (file_id,))
    with sqlite3.connect(source / "soundseeker.db") as connection:
        connection.execute("DELETE FROM audio_files WHERE file_name='bad.wav'")
    meta = json.loads((source / "meta.json").read_text())
    meta["count"] = 2
    (source / "meta.json").write_text(json.dumps(meta))
    changed = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    assert changed["files"] == 2 and changed["generationId"] != first["generationId"]
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0] == 2
        assert connection.execute("SELECT available FROM audio_files WHERE id=?", (file_id,)).fetchone()[0] == 0
        assert connection.execute("SELECT file_id FROM favorites").fetchone()[0] == file_id
    assert import_soundseeker(database, database.parent, source, {"test": "fixture"})["reused"] is True


def test_late_source_write_rejects_import_before_activation_commit(fixture_store, monkeypatch):
    database, source = fixture_store
    first = import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with sqlite3.connect(source / "soundseeker.db") as connection:
        connection.execute("UPDATE audio_files SET sm_description='changed'")
    original = store.fingerprint
    calls = []

    def fingerprint(path):
        calls.append(path)
        if len(calls) == 3:
            raise ValueError("SoundSeeker database has pending writes")
        return original(path)

    monkeypatch.setattr(store, "fingerprint", fingerprint)
    with pytest.raises(ValueError, match="pending writes"):
        import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with connect(database) as connection:
        assert connection.execute("SELECT id FROM vector_generations WHERE state='active'").fetchone()[0] == first["generationId"]
        assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 1

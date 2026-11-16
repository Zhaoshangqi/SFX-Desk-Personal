import json
import sqlite3
import uuid

import numpy as np

from sfx_model_kit.desktop_store import connect, import_soundseeker
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_keyword_refinement_service import seeded_parent
from test_personal_backup import make_service, export


def test_scan_and_classification_batches_only_rebuild_changed_projections(service, tmp_path):
    root = tmp_path / "synthetic"
    root.mkdir()
    paths = [root / f"cachebatch-{index}.wav" for index in range(100)]
    for path in paths:
        path.write_bytes(b"synthetic invalid audio metadata fixture")
    library = str(uuid.uuid4())
    with connect(service.database) as connection:
        connection.execute("INSERT INTO libraries VALUES(?,?,?,'ready',0,0,'now','now')", (library, "cachebatch", str(root)))
    service.jobs._scan_batch(library, paths)
    parent_response = service.search(mode="keyword", limit=1)
    parent = service.search_sessions.get(parent_response["sessionId"])
    first = service.search("cachebatch", mode="keyword", within_session=parent.token)
    assert first["total"] == 100
    cache = service.keyword_projection_cache
    assert cache.statistics["projectedRows"] == len(parent.rows)
    service.jobs._scan_batch(library, paths)
    assert service.search("cachebatch", mode="keyword", within_session=parent.token)["total"] == 100
    assert cache.statistics["projectedRows"] == len(parent.rows)
    with connect(service.database) as connection:
        ids = [row[0] for row in connection.execute("SELECT id FROM audio_files WHERE library_id=? ORDER BY id LIMIT 16", (library,))]
    vector = np.zeros(512, dtype=np.float32)
    vector[0] = 1
    classification = [{"catid": "TEST", "category_en": "BatchCategory", "subcategory_en": "Classified", "confidence": 0.9}]
    records = [(file_id, vector, classification, (path.stat().st_size, path.stat().st_mtime_ns)) for file_id, path in zip(ids, paths[:16])]
    service.jobs._commit_vectors(library, records, {"fixture": "no-model-inference"})
    response = service.search("classified", mode="keyword", within_session=parent.token)
    assert set(service.search_sessions.get(response["sessionId"]).rows["id"]) == set(ids)
    assert cache.statistics["projectedRows"] == len(parent.rows) + 16


def test_same_id_reimport_refreshes_only_changed_import_projection(service, fixture_store):
    database, source = fixture_store
    parent_response = service.search(mode="keyword")
    parent = service.search_sessions.get(parent_response["sessionId"])
    service.search("metal", mode="keyword", within_session=parent.token)
    with sqlite3.connect(source / "soundseeker.db") as writer:
        writer.execute("UPDATE audio_files SET sm_description='reimport needle' WHERE file_name='metal.wav'")
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    result = service.search("needle", mode="keyword", within_session=parent.token)
    assert result["total"] == 1 and result["results"][0]["fileName"] == "metal.wav"
    assert service.keyword_projection_cache.statistics["projectedRows"] == len(parent.rows) + 1


def test_personal_restore_keeps_text_cache_but_rechecks_favorites(make_service, tmp_path):
    service = make_service()
    from sfx_model_kit.desktop_store import put_details
    with connect(service.database) as connection:
        for file_id in (1, 2):
            put_details(connection, file_id, {"description": "metal", "metadata_json": json.dumps({})})
    service.annotate(1, favorite=True)
    parent_response = service.search(mode="keyword")
    parent = service.search_sessions.get(parent_response["sessionId"])
    service.search("metal", mode="keyword", within_session=parent.token)
    backup = export(service, tmp_path)
    service.annotate(1, favorite=False)
    service.annotate(2, favorite=True)
    filtered = service.search("metal", mode="keyword", within_session=parent.token, filters={"favorite": True})
    assert [row["id"] for row in filtered["results"]] == [2]
    preview = service.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "replace"})
    service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    filtered = service.search("metal", mode="keyword", within_session=parent.token, filters={"favorite": True})
    assert [row["id"] for row in filtered["results"]] == [1]
    assert service.keyword_projection_cache.statistics["projectedRows"] == 2


def test_benchmark_mutation_and_capacity_checks_restore_owned_metadata(service):
    from test_keyword_refinement_benchmark import benchmark
    parent, _ = seeded_parent(service, 32)
    response = service.search("metal", mode="keyword", within_session=parent.token)
    expected = service.search_sessions.get(response["sessionId"]).rows.copy()
    report = {}
    benchmark.mutation_and_capacity_checks(service, parent, {"metal": expected}, report)
    assert report["sparseUpdate"]["cache"]["projectedRows"] == 16
    assert report["sparseUpdate"]["identityRevisionUnchanged"]
    assert report["overCapacity"]["observations"][1]["cache"]["hits"] == len(parent.rows)

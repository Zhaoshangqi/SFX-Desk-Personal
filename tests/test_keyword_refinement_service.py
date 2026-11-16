import copy
import json
import uuid
from contextlib import contextmanager

import numpy as np
import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit import keyword_projection_cache
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, put_details
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


def seeded_parent(service, count=620):
    add_catalog(service, count)
    with connect(service.database) as connection:
        entries = connection.execute("SELECT id,file_name FROM audio_files WHERE file_name LIKE 'tone-%' ORDER BY id").fetchall()
        for index, row in enumerate(entries):
            description = "wood hit" if index % 3 == 0 else "metal hit"
            put_details(connection, row["id"], {"description": description, "duration_ms": count - index})
        special = entries[-1]["id"]
        put_details(connection, special, {"description": "do not use this imported fallback", "keywords": "do not use search_text", "duration_ms": None,
                    "metadata_json": json.dumps({"sm_description": "MetalDoor slam", "sm_keywords": "unique-marker", "sm_designer": "SpecialArtist", "path": "not-a-keyword", "search_text": "hidden-token"})})
    result = service.search(mode="keyword", limit=1)
    initial = service.search_sessions.get(result["sessionId"])
    rows = initial.rows[::-1].copy()
    rows["score"] = np.linspace(0.9, 0.1, len(rows))
    rows["semantic"] = np.linspace(0.95, 0.15, len(rows))
    rows["keyword"] = np.nan
    rows["keyword"][::2] = np.linspace(1.0, 2.0, len(rows[::2]))
    metadata = copy.deepcopy(initial.metadata)
    metadata.update(query="semantic parent", mode="semantic", sort="relevance", personalizationMode="boost", personalizationPolicy="usage-prior-v1")
    options = {"query": "semantic parent", "mode": "semantic", "sort": "relevance", "filters": {}}
    signatures = np.frombuffer(initial.member_signatures, dtype=np.uint8).reshape(-1, 32)[::-1].tobytes()
    parent = service.search_sessions.publish(service.search_sessions.prepare_rows(rows, metadata, executed_options=options, member_signatures=signatures))
    return parent, special


def assert_inherited(service, parent, response, expected_ids):
    snapshot = service.search_sessions.get(response["sessionId"])
    assert snapshot.rows["id"].tolist() == expected_ids
    parent_rows = {int(row["id"]): row for row in parent.rows}
    assert all(row.tobytes() == parent_rows[int(row["id"])].tobytes() for row in snapshot.rows)
    assert response["refinement"]["policy"] == "keyword-refinement-v1"
    assert response["refinement"]["scoreOrigin"]["query"] == "semantic parent"
    assert response["scopeTotal"] == len(parent.rows)


def test_full_parent_keyword_language_and_inherited_rank(service, monkeypatch):
    parent, special = seeded_parent(service)
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def trace(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    def forbidden(*args, **kwargs):
        pytest.fail("Keyword refinement must not translate, infer, gate, or personalize")

    monkeypatch.setattr(desktop_service, "catalog_read", trace)
    monkeypatch.setattr(service, "models", forbidden)
    monkeypatch.setattr(service, "translate", forbidden)
    monkeypatch.setattr(desktop_service, "personalize_rankings", forbidden)
    monkeypatch.setattr(desktop_service, "apply_retrieval_policy", forbidden)
    selected = service.search("metal or wood", mode="keyword", within_session=parent.token, limit=1,
                              personalization_mode="demote", retrieval_policy={"version": 1, "mode": "manual", "threshold": 0.99})
    expected = [int(row["id"]) for row in parent.rows if service.detail(int(row["id"]))["fileName"].startswith("tone-") or service.detail(int(row["id"]))["fileName"] == "metal.wav"]
    assert_inherited(service, parent, selected, expected)
    assert len(expected) > 500 and selected["hasMore"]
    assert not any("bm25(" in statement or " MATCH " in statement for statement in statements)
    assert any(" IN (" in statement and "metadata_json" in statement for statement in statements)
    assert not selected.get("retrieval")
    assert selected["refinement"]["scoreOrigin"]["personalizationMode"] == "boost"
    query = service.search('metal -wood wav', mode="keyword", within_session=parent.token)
    assert special in service.search_sessions.get(query["sessionId"]).rows["id"]
    assert all("wood" not in service.detail(int(file_id))["description"] for file_id in service.search_sessions.get(query["sessionId"]).rows["id"])


def test_raw_field_projection_native_fallback_and_no_path_search(service):
    parent, special = seeded_parent(service, 12)
    for query in ("artist", '"MetalDoor slam"', "unique-marker"):
        result = service.search(query, mode="keyword", within_session=parent.token)
        assert_inherited(service, parent, result, [special])
    for query in ("SpecialArtist", "hidden-token", "not-a-keyword", "do not use", "-wood", "wav"):
        assert service.search(query, mode="keyword", within_session=parent.token)["total"] == 0
    exact = service.search("metal", mode="keyword", within_session=parent.token)
    prefix = service.search("met*", mode="keyword", within_session=parent.token)
    assert special in service.search_sessions.get(exact["sessionId"]).rows["id"]
    assert exact["total"] == prefix["total"]


def test_empty_refinement_and_explicit_sorts_do_not_recompute_scores(service):
    parent, _ = seeded_parent(service, 12)
    inherited = service.search("", mode="keyword", within_session=parent.token)
    assert_inherited(service, parent, inherited, parent.rows["id"].tolist())
    for sort in ("name", "duration", "random"):
        result = service.search("metal or wood", mode="keyword", within_session=parent.token, sort=sort)
        snapshot = service.search_sessions.get(result["sessionId"])
        assert result["refinement"]["orderPolicy"] == sort
        assert_inherited(service, parent, result, snapshot.rows["id"].tolist())
        if sort == "name":
            assert [item["fileName"] for item in result["results"]] == sorted([item["fileName"] for item in result["results"]], key=str.casefold)
        elif sort == "duration":
            assert result["results"][-1]["durationMs"] is None


def test_fresh_filters_and_metadata_changes_constrain_full_parent(service):
    parent, special = seeded_parent(service, 12)
    service.annotate(special, favorite=True, tags=["keep"])
    result = service.search("metal", mode="keyword", within_session=parent.token, filters={"favorite": True, "tag": "keep"})
    assert_inherited(service, parent, result, [special])
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps({"sm_description": "paper"}), special))
    assert service.search("metal", mode="keyword", within_session=parent.token, filters={"favorite": True})["total"] == 0
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (special,))
    assert service.search("paper", mode="keyword", within_session=parent.token, filters={"favorite": True})["total"] == 0
    assert parent.rows["id"].tolist().count(special) == 1


def test_cancellation_between_metadata_batches_publishes_no_child(service, monkeypatch):
    parent, _ = seeded_parent(service)
    existing = set(service.search_sessions.snapshots)
    context = RequestContext()
    original = desktop_service.catalog_read
    reads = []

    @contextmanager
    def trace(database):
        with original(database) as connection:
            def observed(statement):
                if statement.startswith("SELECT") and "metadata_json" in statement:
                    reads.append(statement)
                    context.cancel()
            connection.set_trace_callback(observed)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", trace)
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("metal", mode="keyword", within_session=parent.token)
    assert len(reads) == 1
    assert set(service.search_sessions.snapshots) == existing


@pytest.mark.parametrize("external", [False, True])
def test_refinement_snapshot_provenance_survives_tree_restart(service, external):
    parent, special = seeded_parent(service, 12)
    descriptor = {"version": 1, "fileName": "reference.wav", "sha256": "a" * 64, "modelSha256": "b" * 64,
                  "embeddingSpaceId": "clap-lora-v3", "preprocessing": "clap-lora-v3-mean-10s-hop5-ffmpeg-v1", "durationSeconds": 2}
    if external:
        metadata = {**parent.metadata, "mode": "audio", "query": "", "externalReference": descriptor}
        options = {**parent.executed_options, "mode": "audio", "query": "", "externalReference": {**descriptor, "embedding": [1.0] + [0.0] * 511}}
        parent = service.search_sessions.publish(service.search_sessions.prepare_rows(parent.rows, metadata, executed_options=options, member_signatures=parent.member_signatures))
    parent_node = service.save_search_node(str(uuid.uuid4()), parent.token)
    child = service.search("metal -wood", mode="keyword", within_session=parent.token)
    if external:
        assert child["refinement"]["scoreOrigin"]["externalReference"] == descriptor
        assert "externalReference" not in service.search_sessions.get(child["sessionId"]).executed_options
    before = service.search_sessions.get(child["sessionId"])
    node = service.save_search_node(str(uuid.uuid4()), child["sessionId"], parent_node["id"])
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        def forbidden(*args, **kwargs):
            pytest.fail("Refinement restore must not rerun a query")
        reopened.models = forbidden
        restored = reopened.search(tree_node_id=node["id"])
        snapshot = reopened.search_sessions.get(restored["sessionId"])
        assert snapshot.rows.tobytes() == before.rows.tobytes()
        assert restored["refinement"] == child["refinement"]
        grandchild = reopened.search("artist", mode="keyword", within_tree_node_id=node["id"])
        assert grandchild["results"][0]["id"] == special
        assert grandchild["refinement"]["scoreOrigin"] == child["refinement"]["scoreOrigin"]
    finally:
        reopened.close()


def test_refinement_whitespace_survives_request_and_tree_boundaries(service):
    parent, _ = seeded_parent(service, 12)
    parent_node = service.save_search_node(str(uuid.uuid4()), parent.token)
    nodes = []
    for query in ("\u0085", "\u001c", " \ufeff\t"):
        expected_total = 0 if query in ("\u0085", "\u001c") else len(parent.rows)
        child = service.search(query, mode="keyword", within_session=parent.token)
        assert child["total"] == expected_total
        expected_query = query if expected_total == 0 else ""
        assert child["query"] == expected_query
        assert service.search_sessions.get(child["sessionId"]).executed_options["query"] == expected_query
        node = service.save_search_node(str(uuid.uuid4()), child["sessionId"], parent_node["id"])
        assert node["title"] == "搜索结果"
        nodes.append((node["id"], expected_query, expected_total))
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    try:
        for node_id, expected_query, expected_total in nodes:
            restored = reopened.search(tree_node_id=node_id)
            assert restored["total"] == expected_total
            assert restored["query"] == expected_query
            assert reopened.search_sessions.get(restored["sessionId"]).executed_options["query"] == expected_query
        assert reopened.search("\u0085", mode="keyword")["query"] == ""
    finally:
        reopened.close()


def test_root_keyword_behavior_does_not_switch_to_refinement(service):
    parent, _ = seeded_parent(service, 12)
    root = service.search("metal OR wood", mode="keyword")
    assert root["total"] > 0 and "refinement" not in root and root["retrieval"]
    assert service.search("metal or wood", mode="keyword")["total"] == 0
    with pytest.raises(ValueError, match="1024|过长|查询"):
        service.search("a" * 1025, mode="keyword", within_session=parent.token)
    service.search_sessions.snapshots.clear()
    with pytest.raises(ValueError, match="过期|扩大"):
        service.search("metal", mode="keyword", within_session=parent.token)


def test_blank_and_no_positive_queries_do_not_project_unused_metadata(service, monkeypatch):
    parent, special = seeded_parent(service, 12)
    service.annotate(special, favorite=True)
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def trace(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    def forbidden(*args, **kwargs):
        pytest.fail("Blank and no-positive queries do not consume keyword projection")

    monkeypatch.setattr(keyword_projection_cache, "keyword_text", forbidden)
    monkeypatch.setattr(desktop_service, "catalog_read", trace)
    for query, expected_ids in (("", [special]), ("wav", []), ("-wood", [])):
        result = service.search(query, mode="keyword", within_session=parent.token, filters={"favorite": True})
        assert_inherited(service, parent, result, expected_ids)
        assert result["refinement"]["eligibleCount"] == 1
    projections = [statement for statement in statements if statement.startswith("SELECT a.id,")]
    assert len(projections) == 3
    assert all("metadata_json" not in statement and "d.description" not in statement for statement in projections)
    assert all("NULL AS file_name,NULL AS duration_ms" in statement for statement in projections)


def test_positive_refinement_reuses_only_text_and_reads_live_eligibility(service, monkeypatch):
    parent, special = seeded_parent(service, 12)
    cache = service.keyword_projection_cache
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def trace(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", trace)
    first = service.search("metal", mode="keyword", within_session=parent.token)
    initial = service.search_sessions.get(first["sessionId"]).rows.tobytes()
    assert cache.statistics["projectedRows"] == len(parent.rows)
    statements.clear()
    second = service.search("metal", mode="keyword", within_session=parent.token)
    assert service.search_sessions.get(second["sessionId"]).rows.tobytes() == initial
    assert cache.statistics["projectedRows"] == len(parent.rows)
    light = [statement for statement in statements if statement.startswith("SELECT a.id,")]
    assert light and all("NULL AS file_name,NULL AS duration_ms" in statement and "revision" in statement for statement in light)
    assert not any("metadata_json" in statement for statement in light)
    with connect(service.database) as connection:
        put_details(connection, special, {"metadata_json": json.dumps({"sm_description": "wood door"})})
    changed = service.search("metal", mode="keyword", within_session=parent.token)
    assert special not in service.search_sessions.get(changed["sessionId"]).rows["id"]
    assert cache.statistics["projectedRows"] == len(parent.rows) + 1
    service.annotate(special, favorite=True)
    filtered = service.search("wood", mode="keyword", within_session=parent.token, filters={"favorite": True})
    assert_inherited(service, parent, filtered, [special])
    assert cache.statistics["projectedRows"] == len(parent.rows) + 1
    service.close()
    assert cache.retained_rows == 0


def test_legacy_query_falls_back_without_migrating_or_losing_parent(service):
    parent, special = seeded_parent(service, 12)
    service.search("metal", mode="keyword", within_session=parent.token)
    with connect(service.database) as connection:
        for name in keyword_projection_cache.OBJECT_NAMES[1:]:
            connection.execute(f"DROP TRIGGER {name}")
        connection.execute("DROP TABLE catalog_keyword_revisions")
        connection.execute("DELETE FROM schema_migrations WHERE version>=7")
        put_details(connection, special, {"metadata_json": json.dumps({"sm_description": "legacy needle"})})
    result = service.search("needle", mode="keyword", within_session=parent.token)
    assert_inherited(service, parent, result, [special])
    assert service.keyword_projection_cache.retained_rows == 0
    with connect(service.database) as connection:
        assert connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 6
        assert connection.execute("SELECT 1 FROM sqlite_schema WHERE name='catalog_keyword_revisions'").fetchone() is None


def test_commit_between_light_and_heavy_read_keeps_one_projection_snapshot(service, monkeypatch):
    parent, special = seeded_parent(service, 12)
    with connect(service.database) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    original = service.keyword_projection_cache.project
    writes = []

    def project_after_commit(connection, scope, revisions):
        if not writes:
            with connect(service.database) as writer:
                put_details(writer, special, {"metadata_json": json.dumps({"sm_description": "new snapshot needle"})})
            writes.append(special)
        return original(connection, scope, revisions)

    monkeypatch.setattr(service.keyword_projection_cache, "project", project_after_commit)
    first = service.search("artist", mode="keyword", within_session=parent.token)
    assert writes == [special]
    assert_inherited(service, parent, first, [special])
    second = service.search("needle", mode="keyword", within_session=parent.token)
    assert_inherited(service, parent, second, [special])
    assert service.keyword_projection_cache.statistics["projectedRows"] == len(parent.rows) + 1


def test_failed_other_cleanup_still_retires_keyword_cache(service, monkeypatch):
    parent, _ = seeded_parent(service, 12)
    service.search("metal", mode="keyword", within_session=parent.token)
    original = service.studio.close

    def failed_cleanup():
        raise RuntimeError("synthetic cleanup failure")

    monkeypatch.setattr(service.studio, "close", failed_cleanup)
    with pytest.raises(RuntimeError, match="synthetic cleanup failure"):
        service.close()
    monkeypatch.setattr(service.studio, "close", original)
    cache = service.keyword_projection_cache
    assert cache.retained_rows == 0
    service.search("metal", mode="keyword", within_session=parent.token)
    assert cache.retained_rows == 0

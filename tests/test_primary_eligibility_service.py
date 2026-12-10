import json
import uuid
from contextlib import contextmanager

import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, put_details
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


def file_ids(service):
    with connect(service.database) as connection:
        return dict(connection.execute("SELECT file_name,id FROM audio_files"))


def set_primary(service, file_id, value):
    with connect(service.database) as connection:
        raw = connection.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (file_id,)).fetchone()[0]
        metadata = json.loads(raw)
        metadata["is_primary"] = value
        connection.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(metadata), file_id))


def members(service, result):
    return service.search_sessions.get(result["sessionId"]).rows["id"].tolist()


def test_large_home_after_keyword_avoids_row_cache_and_rechecks_edits(service, monkeypatch):
    add_catalog(service, 30)
    ids = file_ids(service)
    cache = service.primary_eligibility_cache
    monkeypatch.setattr(cache, "max_rows", 8)
    service.search("wind", mode="keyword")
    def home():
        return members(service, service.search("", mode="keyword", sort="name"))

    def edit(raw):
        with connect(service.database) as db:
            db.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (raw, ids["metal.wav"]))

    expected = sorted(ids.values(), key={value: name.casefold() for name, value in ids.items()}.__getitem__)
    before = cache.statistics["revisionRows"]
    for raw, included in [(r'{"is_prim\u0061ry":false}', False), ('{"is_primary":1,"is_primary":0}', False),
                          (b'{"is_primary":false}', False), ('{"nested":{"is_primary":0}}', True),
                          ('{invalid', True), ('{"is_primary":"0"}', True)]:
        edit(raw)
        assert home() == [i for i in expected if included or i != ids["metal.wav"]]
    assert cache.statistics["revisionRows"] == before


def test_keyword_filters_do_not_enumerate_nonmatching_catalog_rows(service, monkeypatch):
    add_catalog(service, 620)
    identifiers = file_ids(service)
    set_primary(service, identifiers["metal.wav"], False)
    requested = set()
    original = service.primary_eligibility_cache.eligible_ids

    def observed(connection, scope, file_ids):
        requested.update(file_ids)
        return original(connection, scope, file_ids)

    monkeypatch.setattr(service.primary_eligibility_cache, "eligible_ids", observed)
    result = service.search("metal OR wind type:wav", mode="keyword")
    assert members(service, result) == [identifiers["wind.wav"], identifiers["bad.wav"]]
    assert requested == {identifiers["metal.wav"], identifiers["wind.wav"], identifiers["bad.wav"]}


def test_large_facets_and_home_share_one_selection(service, monkeypatch):
    add_catalog(service, 30)
    ids = file_ids(service)
    with connect(service.database) as db:
        db.execute("INSERT INTO audio_details(file_id,ucs_catid,ucs_category,ucs_subcategory) "
                   "SELECT id,'EXTRA','Extra','Extra' FROM audio_files WHERE id NOT IN (SELECT file_id FROM audio_details)")
        db.execute("UPDATE audio_details SET ucs_catid='OTHER',ucs_category='Secondary' WHERE file_id=?",
                   (ids["metal.wav"],))
    expected = service.facets()["categories"]
    expected = [row for row in expected if row["catid"] != "OTHER"]
    set_primary(service, ids["metal.wav"], False)
    cache = service.primary_eligibility_cache
    cache.clear()
    monkeypatch.setattr(cache, "max_rows", 8)
    before = cache.statistics["revisionRows"]
    assert service.facets()["categories"] == expected
    assert service.search("", mode="keyword", sort="name")["total"] == len(ids) - 1
    assert cache.statistics["revisionRows"] == before
    assert cache.statistics["fullCatalogScans"] == 1
    set_primary(service, ids["metal.wav"], True)
    assert sum(row["count"] for row in service.facets()["categories"]) == len(ids)


@pytest.mark.parametrize("mode,query", [("hybrid", ""), ("keyword", "metal OR wind"), ("semantic", "door"), ("hybrid", "door")])
@pytest.mark.parametrize("sort", ["relevance", "name", "duration", "random"])
def test_fresh_search_excludes_secondary_before_ranking_and_paging(service, mode, query, sort):
    identifiers = file_ids(service)
    set_primary(service, identifiers["metal.wav"], False)
    result = service.search(query, mode=mode, sort=sort, limit=1)
    assert identifiers["metal.wav"] not in members(service, result)
    assert identifiers["wind.wav"] in members(service, result)
    assert result["totalIsExact"] is True
    assert service.detail(identifiers["metal.wav"])["metadata"]["is_primary"] is False


def test_audio_reference_may_be_secondary_but_candidates_must_be_primary(service):
    identifiers = file_ids(service)
    set_primary(service, identifiers["metal.wav"], 0)
    first = service.search(mode="audio", reference_id=identifiers["wind.wav"])
    assert first["total"] == 0
    second = service.search(mode="audio", reference_id=identifiers["metal.wav"])
    assert members(service, second) == [identifiers["wind.wav"]]


@pytest.mark.parametrize("query", ["", "metal", "-wind"])
def test_fresh_refinement_rechecks_primary_without_rewriting_frozen_parent(service, query):
    identifiers = file_ids(service)
    parent = service.search("door", mode="semantic")
    snapshot = service.search_sessions.get(parent["sessionId"])
    frozen = snapshot.rows.tobytes()
    set_primary(service, identifiers["metal.wav"], 0)
    child = service.search(query, mode="keyword", within_session=parent["sessionId"])
    assert identifiers["metal.wav"] not in members(service, child)
    assert child["refinement"]["eligibleCount"] == 1
    assert snapshot.rows.tobytes() == frozen
    assert identifiers["metal.wav"] in members(service, service.search(session_id=parent["sessionId"]))


def test_secondary_change_preserves_saved_tree_but_fresh_descendants_recheck(service):
    identifiers = file_ids(service)
    parent = service.search("door", mode="semantic")
    original = service.search_sessions.get(parent["sessionId"]).rows.tobytes()
    node = service.save_search_node(str(uuid.uuid4()), parent["sessionId"])
    set_primary(service, identifiers["metal.wav"], 0)
    service.close()
    reopened = DesktopService(service.data_root, service.model_root)
    reopened.runtime = service.runtime
    try:
        restored = reopened.search(tree_node_id=node["id"])
        assert reopened.search_sessions.get(restored["sessionId"]).rows.tobytes() == original
        for mode in ("keyword", "semantic", "hybrid"):
            child = reopened.search("metal" if mode == "keyword" else "door", mode=mode, within_tree_node_id=node["id"])
            assert identifiers["metal.wav"] not in members(reopened, child)
    finally:
        reopened.close()


@pytest.mark.parametrize("raw", ["{}", "null", "[]", "invalid", '{"is_primary":null}', '{"is_primary":"0"}'])
def test_legacy_invalid_and_native_pending_remain_eligible(service, raw):
    identifiers = file_ids(service)
    add_catalog(service, 1)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET metadata_json=?", (raw,))
    root = service.search()
    assert root["total"] == 4
    assert identifiers["bad.wav"] in members(service, root)
    child = service.search("", mode="keyword", within_session=root["sessionId"])
    assert child["total"] == 4
    keyword = service.search("metal OR wind OR tone", mode="keyword")
    assert keyword["total"] == 4


def test_primary_is_independent_of_available_and_existing_filters(service):
    identifiers = file_ids(service)
    set_primary(service, identifiers["metal.wav"], 0)
    service.annotate(identifiers["metal.wav"], favorite=True, tags=["keep"])
    service.annotate(identifiers["wind.wav"], favorite=True, tags=["keep"])
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (identifiers["wind.wav"],))
    assert service.search(filters={"favorite": True, "tag": "keep"})["total"] == 0
    set_primary(service, identifiers["metal.wav"], 1)
    assert members(service, service.search(filters={"favorite": True, "tag": "keep"})) == [identifiers["metal.wav"]]


def test_warm_candidates_read_no_metadata_and_single_update_rechecks_one_file(service, monkeypatch):
    identifiers = file_ids(service)
    service.search("door", mode="semantic")
    cache = service.primary_eligibility_cache
    before = cache.statistics["metadataRows"]
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def trace(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", trace)
    service.search("door", mode="semantic")
    assert cache.statistics["metadataRows"] == before
    assert not any(statement.startswith("SELECT") and "metadata_json" in statement for statement in statements)
    set_primary(service, identifiers["metal.wav"], 0)
    service.search("door", mode="semantic")
    assert cache.statistics["metadataRows"] == before + 1
    service.close()
    assert cache.retained_rows == 0


def test_full_parent_filter_spans_batches_and_keeps_inherited_scores(service):
    add_catalog(service, 620)
    parent = service.search(mode="keyword", sort="name", limit=1)
    snapshot = service.search_sessions.get(parent["sessionId"])
    excluded = set(snapshot.rows["id"][::3].tolist())
    with connect(service.database) as connection:
        for file_id in excluded:
            put_details(connection, file_id, {"metadata_json": '{"is_primary":0}'})
    child = service.search("", mode="keyword", within_session=parent["sessionId"], limit=1)
    expected = snapshot.rows[[int(row["id"]) not in excluded for row in snapshot.rows]]
    assert service.search_sessions.get(child["sessionId"]).rows.tobytes() == expected.tobytes()
    assert child["refinement"]["eligibleCount"] == len(expected)


def test_facets_omit_secondary_only_labels_and_keep_health_totals(service):
    identifiers = file_ids(service)
    health_before = service.health()
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET ucs_catid='SECONDARY',ucs_category='Secondary',ucs_subcategory='Only' WHERE file_id=?", (identifiers["metal.wav"],))
    set_primary(service, identifiers["metal.wav"], 0)
    categories = {row["catid"]: row for row in service.facets()["categories"]}
    assert "SECONDARY" not in categories
    assert categories["DOORMetl"]["count"] == 2
    assert sum(row["count"] for row in categories.values()) == service.search()["total"] == 2
    health_after = service.health()
    for key in ("files", "availableFiles", "vectorFiles", "unsearchableFiles"):
        if key in health_before:
            assert health_before[key] == health_after[key]


def test_facets_use_pinned_read_and_warm_cache_then_notice_primary_change(service, monkeypatch):
    identifiers = file_ids(service)
    service.search()
    cache = service.primary_eligibility_cache
    before = cache.statistics["metadataRows"]
    original = desktop_service.catalog_read
    reads = []

    @contextmanager
    def pinned(database):
        with original(database) as connection:
            reads.append(connection)
            assert connection.in_transaction
            assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", pinned)
    assert sum(row["count"] for row in service.facets()["categories"]) == 3
    assert len(reads) == 1
    assert cache.statistics["metadataRows"] == before
    set_primary(service, identifiers["metal.wav"], False)
    assert sum(row["count"] for row in service.facets()["categories"]) == 2
    assert cache.statistics["metadataRows"] == before + 1


def test_facets_publishes_one_complete_cache_across_metadata_batches(service, monkeypatch):
    add_catalog(service, 1200)
    with connect(service.database) as connection:
        connection.execute("INSERT INTO audio_details(file_id,ucs_catid,ucs_category,ucs_subcategory) "
                           "SELECT id,'SYNTHETIC','Synthetic','Only' FROM audio_files WHERE id NOT IN (SELECT file_id FROM audio_details)")
    cache = service.primary_eligibility_cache
    cache.clear()
    publications = []
    original = cache._disk.publish

    def publish(binding, entries, observed, owner, **options):
        publications.append(len(entries))
        return original(binding, entries, observed, owner, **options)

    monkeypatch.setattr(cache._disk, "publish", publish)
    categories = service.facets()["categories"]
    assert sum(row["count"] for row in categories) == 1203
    assert publications == [1203]
    assert service.facets()["categories"] == categories
    assert publications == [1203]


def test_facets_names_come_from_first_primary_row_in_query_order(service):
    identifiers = file_ids(service)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET ucs_catid='SAME',ucs_category='Primary',ucs_subcategory='Correct'")
        connection.execute("UPDATE audio_details SET ucs_category='Secondary',ucs_subcategory='Wrong' WHERE file_id=?",
                           (identifiers["metal.wav"],))
    set_primary(service, identifiers["metal.wav"], False)
    categories = service.facets()["categories"]
    assert len(categories) == 1
    assert categories[0]["catid"] == "SAME"
    assert categories[0]["category"] == "Primary"
    assert categories[0]["subcategory"] == "Correct"
    assert categories[0]["count"] == 2

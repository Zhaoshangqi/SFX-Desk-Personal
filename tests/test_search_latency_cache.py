from contextlib import contextmanager
import json

import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_warm_hybrid_skips_unchanged_full_text_projection_scan(service, monkeypatch):
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def observed(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", observed)
    expected = service.search("metal", mode="hybrid")
    statements.clear()
    actual = service.search("metal", mode="hybrid")
    assert actual["results"] == expected["results"]
    assert not any("SELECT a.id,a.library_id,a.available,d.source_id,k.revision" in sql for sql in statements)


def test_warm_primary_eligibility_avoids_rechecking_all_row_revisions(service):
    expected = service.search("metal", mode="hybrid")
    before = service.primary_eligibility_cache.statistics
    actual = service.search("metal", mode="hybrid")
    assert actual["results"] == expected["results"]
    assert service.primary_eligibility_cache.statistics["revisionRows"] == before["revisionRows"]


def test_history_commits_do_not_invalidate_material_projection_cache(service, monkeypatch):
    first = service.search("metal", mode="hybrid")
    assert service.history.flush(timeout=3)["drained"]
    before = service.primary_eligibility_cache.statistics

    def unnecessary_sync(*arguments):
        raise AssertionError("Search history is not a material revision")

    monkeypatch.setattr(service.semantic_text_index, "_sync", unnecessary_sync)
    second = service.search("metal", mode="hybrid")
    assert first["results"] == second["results"]
    assert service.primary_eligibility_cache.statistics["revisionRows"] == before["revisionRows"]


def test_pinned_old_and_fresh_snapshots_do_not_share_wrong_cached_projection(service):
    first = service.search("metal", mode="hybrid")
    file_id = first["results"][0]["id"]
    index = service.semantic_text_index
    with connect(service.database) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
    with desktop_service.catalog_read(service.database) as old:
        before = index.search(old, '"metal"')
        with connect(service.database) as writer:
            raw = json.loads(writer.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (file_id,)).fetchone()[0])
            raw["sm_keywords"] = "novelword"
            writer.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(raw), file_id))
        with desktop_service.catalog_read(service.database) as fresh:
            assert index.search(fresh, '"novelword"')
        assert index.search(old, '"metal"') == before
        assert index.search(old, '"novelword"') == []
    with desktop_service.catalog_read(service.database) as fresh:
        assert index.search(fresh, '"novelword"')


def test_interleaved_selection_and_row_admission_respect_memory_cap(service, monkeypatch):
    from sfx_model_kit import primary_eligibility_cache

    cache = primary_eligibility_cache.PrimaryEligibilityCache(service.database, max_rows=3, max_bytes=1200)
    original = primary_eligibility_cache.primary_eligible
    nested = False

    def interleave(raw):
        nonlocal nested
        if not nested:
            nested = True
            with desktop_service.catalog_read(service.database) as inner, cache.scope(inner) as inner_scope:
                cache.eligible_ids(inner, inner_scope, [1])
        return original(raw)

    monkeypatch.setattr(primary_eligibility_cache, "primary_eligible", interleave)
    with desktop_service.catalog_read(service.database) as outer, cache.scope(outer) as outer_scope:
        cache.eligible_ids(outer, outer_scope, [1, 2])
    assert cache.retained_bytes <= cache.max_bytes


@pytest.mark.parametrize("change", ["metadata", "available", "source_id", "revision"])
def test_warm_hybrid_does_not_hide_catalog_changes(service, change):
    original = service.search("metal", mode="hybrid")
    file_id = original["results"][0]["id"]
    with connect(service.database) as connection:
        if change == "metadata":
            raw = json.loads(connection.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (file_id,)).fetchone()[0])
            raw["is_primary"] = 0
            connection.execute("UPDATE audio_details SET metadata_json=? WHERE file_id=?", (json.dumps(raw), file_id))
        elif change == "available":
            connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (file_id,))
        elif change == "source_id":
            connection.execute("UPDATE audio_details SET source_id='wrong' WHERE file_id=?", (file_id,))
        else:
            connection.execute("DELETE FROM catalog_keyword_revisions WHERE file_id=?", (file_id,))
    if change in ("source_id", "revision"):
        with pytest.raises(ValueError, match="身份|修订"):
            service.search("metal", mode="hybrid")
    else:
        result = service.search("metal", mode="hybrid")
        assert file_id not in {row["id"] for row in result["results"]}

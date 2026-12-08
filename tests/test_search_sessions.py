from types import SimpleNamespace

import pytest

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.search_sessions import SearchSessions, SearchSnapshotUnavailable
from test_desktop_service import service
from test_desktop_store import fixture_store


def add_catalog(service, count=850):
    with connect(service.database) as connection:
        library = connection.execute("SELECT id FROM libraries LIMIT 1").fetchone()[0]
        connection.executemany(
            "INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,?,?,?,?,?,?,?,'2026-09-07')",
            [(library, f"E:/fixture/tone-{index:04}.wav", f"tone-{index:04}.wav", f"tone-{index:04}", "wav", "E:/fixture", 1, 1) for index in range(count)],
        )


def test_keyword_sort_covers_matches_beyond_old_candidate_limit(service):
    add_catalog(service)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET file_name='aaa-tone.wav' WHERE file_name='tone-0849.wav'")
    result = service.search("tone", mode="keyword", sort="name", limit=1)
    assert result["results"][0]["fileName"] == "aaa-tone.wav"
    assert result["total"] == 850
    assert result["totalIsExact"] is True


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid", "audio"])
def test_duration_sort_applies_to_every_mode(service, mode):
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET duration_ms=100 WHERE file_id=(SELECT id FROM audio_files WHERE file_name='wind.wav')")
        reference = connection.execute("SELECT id FROM audio_files WHERE file_name='bad.wav'").fetchone()[0]
    service.runtime.embed_audio = lambda path: service.runtime.embed_text("tone")
    service.file_path = lambda file_id: "unused.wav"
    result = service.search("metal OR wind" if mode != "audio" else "", mode=mode, sort="duration", reference_id=reference if mode == "audio" else None)
    assert result["results"][0]["fileName"] == "wind.wav"


def test_session_pages_preserve_random_order_and_membership(service):
    add_catalog(service, 20)
    first = service.search(sort="random", limit=2)
    token = first["sessionId"]
    snapshot = service.search(session_id=token, limit=500)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0")
    pages = [service.search(session_id=token, offset=offset, limit=2) for offset in range(0, 23, 2)]
    assert [item["id"] for page in pages for item in page["results"]] == [item["id"] for item in snapshot["results"]]
    assert all(page["total"] == 23 for page in pages)
    assert len({item["id"] for page in pages for item in page["results"]}) == 23
    assert not pages[-1]["hasMore"]


def test_refinement_intersects_entire_parent_not_just_visible_page(service):
    add_catalog(service, 20)
    parent = service.search("tone", mode="keyword", limit=1)
    refined = service.search("0019", mode="keyword", within_session=parent["sessionId"])
    assert [item["fileName"] for item in refined["results"]] == ["tone-0019.wav"]
    assert refined["withinResults"] is True
    assert refined["scopeTotal"] == 20
    assert not service.search("metal", mode="keyword", within_session=parent["sessionId"])["results"]
    with connect(service.database) as connection:
        assert not connection.execute("SELECT 1 FROM search_history WHERE query='0019'").fetchone()


def test_paging_does_not_repeat_model_or_history_and_rejects_conflicting_query(service):
    result = service.search("door", mode="semantic", limit=1)
    service.runtime.embed_text = lambda text: pytest.fail("Paging must not encode again")
    page = service.search(session_id=result["sessionId"], limit=1, offset=1)
    assert len(page["results"]) == 1
    assert page["total"] == result["total"] == 2
    with pytest.raises(ValueError, match="分页"):
        service.search(session_id=result["sessionId"], query="different")


def test_unsaved_search_can_page_after_overnight_idle_without_rerunning(service, monkeypatch):
    add_catalog(service, 425)
    clock = [10.0]
    monkeypatch.setattr("sfx_model_kit.search_sessions.time", SimpleNamespace(monotonic=lambda: clock[0]), raising=False)
    first = service.search("tone", mode="keyword", sort="name")
    expected = service.search(session_id=first["sessionId"], offset=200)
    clock[0] += 24 * 60 * 60
    page = service.search(session_id=first["sessionId"], offset=200)
    assert page["sessionId"] == first["sessionId"]
    assert page["total"] == first["total"] == 425
    assert [row["id"] for row in page["results"]] == [row["id"] for row in expected["results"]]
    assert service.list_search_nodes()["nodes"] == []


def test_missing_scope_never_falls_back_to_all_files(service):
    result = service.search()
    service.search_sessions = SearchSessions()
    with pytest.raises(ValueError, match="未扩大搜索范围"):
        service.search(session_id=result["sessionId"])
    with pytest.raises(ValueError, match="未扩大搜索范围"):
        service.search(within_session=result["sessionId"])


def test_invalid_sort_rejected_before_inference_or_history(service):
    service.runtime.embed_text = lambda text: pytest.fail("Validate sort before inference")
    with pytest.raises(ValueError, match="排序"):
        service.search("door", mode="semantic", sort="invalid")
    with connect(service.database) as connection:
        assert not connection.execute("SELECT 1 FROM search_history WHERE query='door'").fetchone()


def test_snapshot_memory_is_bounded_and_recent_pages_survive_eviction():
    sessions = SearchSessions(max_sessions=2, max_rows=3)
    first = sessions.put([(1, None)], {}, {}, {})
    second = sessions.put([(2, .5)], {}, {}, {})
    assert first.rows.nbytes == 32
    with pytest.raises(ValueError):
        first.rows[0]["id"] = 10
    sessions.get(first.token)
    third = sessions.put([(3, None), (4, None)], {}, {}, {})
    assert sessions.get(first.token) is first
    assert sessions.get(third.token) is third
    with pytest.raises(SearchSnapshotUnavailable, match="淘汰"):
        sessions.get(second.token)
    with pytest.raises(ValueError, match="容量"):
        sessions.put([(10, None)] * 4, {}, {}, {})
    assert sessions.get(first.token) is first


def test_narrow_keyword_result_fits_even_when_catalog_exceeds_snapshot_capacity(service):
    service.search_sessions.max_rows = 2
    result = service.search("metal", mode="keyword")
    assert result["total"] == 1

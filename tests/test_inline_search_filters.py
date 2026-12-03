from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_store import connect, put_details
from test_desktop_service import FakeRuntime, service
from test_desktop_store import fixture_store


@pytest.fixture
def inline_catalog(service):
    with connect(service.database) as connection:
        library = connection.execute("SELECT id FROM libraries").fetchone()[0]
        rows = (
            ("slam-short.wav", "wav", 1999),
            ("slam-tiny.wav", "wav", 90),
            ("slam-edge.wav", "wav", 2000),
            ("slam-long.wav", "wav", 6000),
            ("slam-short.flac", "flac", 900),
            ("slam-unknown.wav", "wav", None),
        )
        for name, extension, duration in rows:
            inserted = connection.execute(
                "INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) "
                "VALUES(?,?,?,?,?,?,1,1,'fixture')",
                (library, f"Z:/SFX/{name}", name, name.split(".")[0], extension, "Z:/SFX"),
            )
            put_details(connection, inserted.lastrowid, {"description": "metal slam", "duration_ms": duration})
    return service


def names(result):
    return [item["fileName"] for item in result["results"]]


def test_keyword_clauses_are_anded_before_paging_and_saved_verbatim(inline_catalog):
    service = inline_catalog
    query = "slam dur:<2s type:WAV"
    result = service.search(query, mode="keyword", limit=1, sort="name")
    assert names(result) == ["slam-short.wav"]
    assert result["total"] == 2 and result["hasMore"]
    assert names(service.search(session_id=result["sessionId"], offset=1)) == ["slam-tiny.wav"]
    assert service.search_sessions.get(result["sessionId"]).executed_options["query"] == query
    assert result["query"] == query
    assert service.search(query, mode="keyword", filters={"extension": "flac"})["total"] == 0
    assert service.search(query, mode="keyword", filters={"extension": "wav"})["total"] == 2
    assert service.search(query, mode="keyword", filters={"minDuration": 2})["total"] == 0
    expanded = service.search("slam dur:<20s type:wav", mode="keyword")
    assert set(names(expanded)) == {"slam-short.wav", "slam-tiny.wav", "slam-edge.wav", "slam-long.wav"}
    node = service.save_search_node(str(uuid4()), result["sessionId"])
    restored = service.search(tree_node_id=node["id"], limit=1, offset=1)
    assert names(restored) == ["slam-tiny.wav"]
    assert restored["query"] == query


def test_only_sound_description_reaches_translation_and_embedding(service, monkeypatch):
    translated = []
    embedded = []
    monkeypatch.setattr(service, "translate", lambda text, **kwargs: translated.append(text) or {"translated": "metal door"})
    monkeypatch.setattr(service, "runtime", SimpleNamespace(embed_text=lambda text: embedded.append(text) or FakeRuntime().embed_text(text)))
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET duration_ms=2000 WHERE file_id=(SELECT id FROM audio_files WHERE file_name='wind.wav')")
    for mode in ("semantic", "hybrid"):
        result = service.search("金属撞击 dur:<2s type:wav", mode=mode)
        assert names(result) == ["metal.wav"], result["warning"]
    assert translated == ["金属撞击"] * 2
    assert embedded == ["metal door"] * 2


def test_filter_only_and_refinement_keep_existing_scope_without_models(inline_catalog, monkeypatch):
    service = inline_catalog
    monkeypatch.setattr(service, "models", lambda: pytest.fail("Filter-only search must not run inference"))
    parent = service.search("slam type:wav", mode="keyword", limit=1)
    refined = service.search("dur:>=1s dur:<=2s", mode="keyword", within_session=parent["sessionId"])
    assert set(names(refined)) == {"slam-edge.wav", "slam-short.wav"}
    assert refined["scopeTotal"] == parent["total"]
    result = service.search("type:.wav dur:=2000ms")
    assert set(names(result)) == {"slam-edge.wav"}
    assert result["translatedQuery"] is None
    assert result.get("historyReceipt")


@pytest.mark.parametrize("query", ["slam dur:<2kg", "dur:", "type:", "type:*.wav", "dur:NaN", "dur:<-2s", "dur:>2.0001s"])
def test_malformed_known_conditions_fail_with_helpful_error_and_no_snapshot(inline_catalog, query):
    before = set(inline_catalog.search_sessions.snapshots)
    with pytest.raises(ValueError, match=r"(dur:|type:)"):
        inline_catalog.search(query)
    assert set(inline_catalog.search_sessions.snapshots) == before


def test_quoted_text_and_legacy_fts_columns_are_not_parsed_as_filters(service):
    assert service.search('file_name:metal type:wav', mode="keyword")["total"] == 1
    assert service.search('"type:wav" dur:<2s', mode="keyword")["total"] == 0


def test_new_threshold_reuses_duration_scope_until_catalog_changes(inline_catalog, monkeypatch):
    service = inline_catalog
    statements = []
    original = desktop_service.catalog_read

    @contextmanager
    def traced(database):
        with original(database) as connection:
            connection.set_trace_callback(statements.append)
            yield connection

    monkeypatch.setattr(desktop_service, "catalog_read", traced)
    assert set(names(service.search("slam dur:<2s type:wav", mode="keyword"))) == {"slam-short.wav", "slam-tiny.wav"}
    statements.clear()
    assert names(service.search("slam type:wav dur:<1s", mode="keyword")) == ["slam-tiny.wav"]
    assert not any(sql.startswith("SELECT a.id") and " WHERE a.available=1" in sql and "LEFT JOIN audio_details d" in sql
                   and "bm25(" not in sql for sql in statements)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET duration_ms=2000 WHERE file_id=(SELECT id FROM audio_files WHERE file_name='slam-tiny.wav')")
    assert service.search("slam type:wav dur:<1s", mode="keyword")["total"] == 0

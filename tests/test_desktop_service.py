import json
import shutil
import sqlite3

import numpy as np
import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, import_soundseeker
from test_desktop_store import fixture_store


class FakeRuntime:
    _text_restart = None

    def embed_text(self, text):
        embedding = np.zeros((1, 512), dtype=np.float32)
        embedding[0, 0] = 1
        return embedding


def test_missing_source_reports_configured_replacement_root(service, tmp_path):
    file_id = service.search()['results'][0]['id']
    missing = tmp_path / 'offline' / 'hit.wav'
    replacement = tmp_path / 'replacement-offline'
    with connect(service.database) as connection:
        library_id = connection.execute('SELECT library_id FROM audio_files WHERE id=?', (file_id,)).fetchone()[0]
        connection.execute('UPDATE audio_files SET path=? WHERE id=?', (str(missing), file_id))
        connection.execute('INSERT OR REPLACE INTO path_aliases VALUES(?,?,?)',
                           (library_id, str(missing.parent), str(replacement)))
    with pytest.raises(FileNotFoundError) as error:
        service.file_path(file_id)
    assert str(replacement) in str(error.value)
    assert '无需重新扫描' in str(error.value)


def test_source_routes_prefer_original_then_most_specific_mapping(service, tmp_path):
    file_id = service.search()['results'][0]['id']
    source = tmp_path / 'offline' / 'impacts' / 'hit.wav'
    broad = tmp_path / 'broad' / 'impacts' / 'hit.wav'
    specific = tmp_path / 'specific' / 'hit.wav'
    for path in (broad, specific):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'fixture')
    with connect(service.database) as connection:
        library_id = connection.execute('SELECT library_id FROM audio_files WHERE id=?', (file_id,)).fetchone()[0]
        connection.execute('UPDATE audio_files SET path=? WHERE id=?', (str(source), file_id))
        connection.executemany('INSERT INTO path_aliases VALUES(?,?,?)', [
            (library_id, str(source.parent.parent), str(broad.parent.parent)),
            (library_id, str(source.parent), str(specific.parent)),
        ])
    assert service.file_path(file_id) == specific
    specific.unlink()
    assert service.file_path(file_id) == broad
    source.parent.mkdir(parents=True)
    source.write_bytes(b'original')
    assert service.file_path(file_id) == source


@pytest.fixture
def service(fixture_store, tmp_path):
    database, source = fixture_store
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    instance = DesktopService(database.parent, tmp_path / "models")
    instance.runtime = FakeRuntime()
    try:
        yield instance
    finally:
        instance.close()


def test_semantic_search_uses_ordered_ids_and_filters_before_ranking(service):
    result = service.search("door", mode="semantic", limit=1)
    assert result["results"][0]["fileName"] == "metal.wav"
    assert result["results"][0]["semanticScore"] == 1
    metal_id = result["results"][0]["id"]
    service.annotate(metal_id, favorite=True)
    filtered = service.search("door", mode="hybrid", filters={"favorite": True})
    assert [item["id"] for item in filtered["results"]] == [metal_id]
    assert filtered["results"][0]["keywordScore"] is not None
    similar = service.search(mode="audio", reference_id=metal_id)
    assert metal_id not in [item["id"] for item in similar["results"]]


def test_legacy_macos_sidecar_is_hidden_and_never_reaches_preview(service, tmp_path):
    folder = tmp_path / "Lib" / "nested" / "__MaCoSx"
    folder.mkdir(parents=True)
    fake = folder / "._ambient.wav"
    fake.write_bytes(b"\x00\x05\x16\x07" + b"\0" * 208)
    with connect(service.database) as connection:
        file_id, library_id = connection.execute("SELECT id,library_id FROM audio_files WHERE file_name='bad.wav'").fetchone()
        connection.execute("UPDATE libraries SET root_path=? WHERE id=?", (str(folder.parent.parent), library_id))
        connection.execute("UPDATE audio_files SET path=?,parent_path=?,file_name=?,size_bytes=212 WHERE id=?",
                           (str(fake), str(folder), fake.name, file_id))

    assert file_id not in [row["id"] for row in service.search()["results"]]
    assert service.search(filters={"libraryId": library_id, "pathPrefix": str(folder)})["total"] == 0
    with pytest.raises(ValueError, match="macOS.*不是音频"):
        service.preview(file_id)
    assert fake.read_bytes().startswith(b"\x00\x05\x16\x07")
    with connect(service.database) as connection:
        assert connection.execute("SELECT available FROM audio_files WHERE id=?", (file_id,)).fetchone()[0] == 1


def test_scoped_audio_similarity_sorts_the_snapshot_and_excludes_the_reference(service, monkeypatch):
    rows = service.search()["results"]
    by_name = {row["fileName"]: row for row in rows}
    reference, close, distant = (by_name[name] for name in ("metal.wav", "wind.wav", "bad.wav"))
    assert close["libraryId"] == reference["libraryId"] == distant["libraryId"]
    monkeypatch.setattr(service, "_semantic", lambda *_args, **_options: [(close["id"], 0.9), (distant["id"], 0.3)])
    options = {"mode": "audio", "reference_id": reference["id"], "filters": {"libraryId": reference["libraryId"]}, "limit": 1}
    descending = service.search(sort="similarity-desc", **options)
    ascending = service.search(sort="similarity-asc", **options)
    assert descending["total"] == ascending["total"] == 2
    assert [row["id"] for row in descending["results"]] == [close["id"]]
    assert descending["results"][0]["semanticScore"] == pytest.approx(0.9)
    assert [row["id"] for row in ascending["results"]] == [distant["id"]]
    assert ascending["results"][0]["semanticScore"] == pytest.approx(0.3)
    second = service.search(session_id=ascending["sessionId"], limit=1, offset=1)
    assert [row["id"] for row in second["results"]] == [close["id"]]


def test_scoped_audio_similarity_cannot_broaden_the_selected_library(service):
    reference = service.search()["results"][0]
    with pytest.raises(ValueError, match="参考"):
        service.search(mode="audio", reference_id=reference["id"], sort="similarity-desc",
                       filters={"libraryId": reference["libraryId"], "pathPrefix": "Z:\\SFX\\not-the-pack"})
    with pytest.raises(ValueError, match="参考"):
        service.search(mode="audio", sort="similarity-asc")


def test_audio_similarity_searches_vectors_in_other_libraries_and_keeps_scope_on_sort_or_page(service, fixture_store, tmp_path):
    _, source = fixture_store
    other = tmp_path / "second-library"
    shutil.copytree(source, other)
    meta = other / "meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "active_source_path": "Y:\\Other", "display_name": "Other"}))
    with sqlite3.connect(other / "soundseeker.db") as connection:
        connection.execute("UPDATE audio_files SET file_path=? || file_name, file_name='other-' || file_name",
                           ("Y:\\Other\\other-",))
    imported = import_soundseeker(service.database, service.data_root, other, {"test": "fixture"})
    reference = next(row for row in service.search()["results"] if row["fileName"] == "metal.wav")
    assert imported["libraryId"] != reference["libraryId"]
    options = {"mode": "audio", "reference_id": reference["id"], "limit": 1}
    descending = service.search(sort="similarity-desc", **options)
    first = descending["results"][0]
    assert first["fileName"] == "other-metal.wav"
    assert first["libraryId"] == imported["libraryId"]
    assert first["semanticScore"] == pytest.approx(1.0)
    assert descending["total"] == 3
    second = service.search(session_id=descending["sessionId"], limit=2, offset=1)
    assert {row["fileName"] for row in second["results"]} == {"wind.wav", "other-wind.wav"}
    ascending = service.search(sort="similarity-asc", **options)
    assert ascending["results"][0]["semanticScore"] == pytest.approx(0.0)
    restricted = service.search(sort="similarity-desc", filters={"libraryIds": [reference["libraryId"]]}, **options)
    assert restricted["total"] == 1
    assert restricted["results"][0]["fileName"] == "wind.wav"


def test_hybrid_uses_weighted_semantic_fusion_not_rank_reciprocals(service):
    result = service.search("door", mode="hybrid")
    first = result["results"][0]
    assert first["fileName"] == "metal.wav"
    assert first["score"] == pytest.approx(1.0)
    assert first["keywordScore"] == pytest.approx(1.0)
    assert result["retrieval"]["rankingAlgorithm"] == "native-bm25-clap-v1"
    assert service.search("the door.", mode="hybrid")["results"][0]["id"] == first["id"]


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_sound_domain_preparation_reaches_embedding_and_lexical_search(service, monkeypatch, mode):
    encoded = []
    runtime = FakeRuntime()
    monkeypatch.setattr(service.runtime, "embed_text", lambda text: encoded.append(text) or runtime.embed_text(text))
    result = service.search("弓箭", mode=mode)
    assert result["warning"] is None
    assert result["translatedQuery"] == "bow and arrow shoot"
    assert encoded == ["bow and arrow shoot"]
    assert result["retrieval"]["requestedMode"] == "all"
    assert result["total"] == 2
    if mode == "hybrid":
        assert '"arrow"' in result["retrieval"]["keywordExpression"]
        assert '"archers"' not in result["retrieval"]["keywordExpression"]


def test_keyword_search_keeps_literal_chinese_without_domain_preparation(service, monkeypatch):
    monkeypatch.setattr(service, "translate", lambda text: pytest.fail("Keyword search is literal"))
    result = service.search("弓箭", mode="keyword")
    assert result.get("translatedQuery") is None


def test_keyword_metadata_pagination_and_explicit_chinese_degradation(service):
    keyword = service.search('"metal door"', mode="keyword")
    assert keyword["results"][0]["fileName"] == "metal.wav"
    page_one = service.search(limit=2)
    page_two = service.search(limit=2, offset=2)
    assert page_one["hasMore"]
    assert len(page_two["results"]) == 1
    assert page_one["total"] == 3
    assert service.search("金属门", mode="semantic")["warning"]


def test_changed_file_invalidates_old_vector_but_keeps_favorite(service):
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
        connection.execute("INSERT INTO favorites VALUES(?,'keep')", (file_id,))
        connection.execute("UPDATE audio_files SET size_bytes=999 WHERE id=?", (file_id,))
    assert all(item["id"] != file_id for item in service.search("door", mode="semantic")["results"])
    assert service.detail(file_id)["favorite"]


def test_export_collision_preserves_source_and_existing_destination(service, tmp_path):
    source = tmp_path / "metal.wav"
    source.write_bytes(b"source contents")
    target = tmp_path / "export"
    target.mkdir()
    (target / source.name).write_bytes(b"existing contents")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    result = service.export([file_id], str(target))
    assert result["count"] == 1
    assert (target / "metal_export_1.wav").read_bytes() == b"source contents"
    assert (target / source.name).read_bytes() == b"existing contents"
    assert source.read_bytes() == b"source contents"

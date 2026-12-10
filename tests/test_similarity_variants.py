import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_scheduler import METHOD_LANES


@pytest.fixture
def service(tmp_path):
    schema = Path(__file__).parents[1] / "src/sfx_model_kit/desktop_initial_schema.sql"
    with closing(sqlite3.connect(tmp_path / "app.sqlite3")) as connection:
        connection.executescript(schema.read_text())
    instance = DesktopService(tmp_path, tmp_path / "models")
    try:
        with connect(instance.database) as connection:
            for library in ("lib", "other"):
                connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES(?,?,?,'now','now')",
                                   (library, library, str(tmp_path / library)))
        yield instance
    finally:
        instance.close()


def add_files(service, specs):
    with connect(service.database) as connection:
        for file_id, name, library, pack, collection in specs:
            folder = service.data_root / library / pack
            path = folder / name
            connection.execute(
                "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) "
                "VALUES(?,?,?,?,?,?,?,32,1,'now')",
                (file_id, library, str(path), name, path.stem, path.suffix[1:], str(folder)))
            connection.execute("INSERT INTO audio_details(file_id,collection,description,duration_ms,sample_rate,channels) "
                               "VALUES(?,?,'test recording',2300,48000,2)", (file_id, collection))


def search(service, scored, sort="similarity-desc"):
    service.runtime = SimpleNamespace(embed_audio=lambda path: np.ones(512, dtype=np.float32))
    service.file_path = lambda file_id: service.data_root / "reference.wav"
    service._semantic = lambda connection, embedding, allowed, limit, **kw: [
        (i, score) for i, score in sorted(scored, key=lambda pair: (-pair[1], pair[0])) if i in allowed]
    first = service.search(mode="audio", reference_id=1, limit=1, sort=sort)
    assert first["total"] == len(scored), first.get("warning")
    return first["sessionId"]


@pytest.fixture
def recordings(service):
    names = ["reference.wav", "Door Close Take 01 Mic Far.wav", "Door Close Take 01 Mic Near.wav",
             "Door Close Take 01 Close Mic.wav", "Door Close Take 02 Far.wav", "Door Open Take 01 Mic Near.wav",
             "Door Close.wav", "Door Open.wav", "Door Near.wav", "Door Far.wav",
             "Door Close Take 01 Mic Near.flac", "Door Close Take 01 Short Edit.wav"]
    add_files(service, [(i, name, "lib", "pack", "A") for i, name in enumerate(names, 1)] + [
        (13, names[2], "lib", "pack2", "A"), (14, names[2], "other", "pack", "A"),
        (15, "Door Close Take 01 Long Edit.wav", "lib", "pack", "B")])
    return [(i, {2: .31, 3: .99, 4: .99, 12: .13}.get(i, i / 100)) for i in range(2, 16)]


@pytest.mark.parametrize("sort", ["similarity-asc", "similarity-desc", "name"])
def test_groups_and_members_are_slices_of_raw_records(service, recordings, sort):
    token = search(service, recordings, sort)
    snap = service.search_sessions.get(token)
    before = snap.rows.tobytes()
    raw = service.search(session_id=token)["results"]
    expected = {3: {2, 4, 12}, 10: {9}}
    hidden = set.union(*expected.values())
    groups = [dict(file=f, variantCount=1 + len(expected.get(f["id"], ()))) for f in raw if f["id"] not in hidden]
    service.models = service._semantic = service.organization.record_search = lambda *a, **kw: pytest.fail("search reran")
    for offset in range(0, len(groups) + 2, 2):
        assert service.dispatch("similarity_variants", {"session_id": token, "limit": 2, "offset": offset}) == {
            "total": len(groups), "sourceTotal": len(raw), "offset": offset, "results": groups[offset:offset + 2]}
    for rep, members in {**expected, 5: set()}.items():
        children = [dict(file=f, variantCount=1) for f in raw if f["id"] in members]
        for offset in range(len(children) + 1):
            assert service.similarity_variants(session_id=token, group_id=rep, offset=offset, limit=1) == {
                "total": len(children), "sourceTotal": len(raw), "offset": offset, "results": children[offset:offset + 1]}
    assert not snap.rows.flags.writeable and snap.rows.tobytes() == before
    assert service.search(session_id=token)["results"] == raw
    assert METHOD_LANES["similarity_variants"] == "query"


def test_grouping_spans_query_batches_and_only_hydrates_the_page(service, monkeypatch):
    names = ["Reference.wav", "Impact 32 Near.wav", *(f"Marker {i}.wav" for i in range(510)), "Impact 32 Far.wav"]
    add_files(service, [(i, name, "lib", "pack", "") for i, name in enumerate(names, 1)])
    token = search(service, [(i, i / 1000) for i in range(2, len(names) + 1)], "similarity-asc")
    original, calls = service._records, []

    def observe(connection, ids):
        assert connection.in_transaction and connection.execute("PRAGMA query_only").fetchone()[0]
        calls.append(ids)
        return original(connection, ids)

    monkeypatch.setattr(service, "_records", observe)
    result = service.similarity_variants(session_id=token, offset=510, limit=1)
    assert (result["total"], result["sourceTotal"]) == (511, 512)
    assert [(r["file"]["id"], r["variantCount"]) for r in result["results"]] == [(513, 2)]
    assert calls == [[513]]


def test_restore_eviction_and_stale_off_page_identity(service, recordings):
    token = search(service, recordings)
    node = service.save_search_node(str(uuid.uuid4()), token)["id"]
    expected = service.similarity_variants(session_id=token, limit=1)
    service.search_sessions.max_sessions = 1
    service.search_sessions.put([], {}, {}, {})
    with pytest.raises(ValueError):
        service.similarity_variants(session_id=token)
    assert service.similarity_variants(tree_node_id=node, limit=1) == expected
    assert len(service.search_sessions.snapshots) == 1 and token not in service.search_sessions.snapshots
    restored = service.search(tree_node_id=node, limit=1)["sessionId"]
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET modified_ns=modified_ns+1 WHERE id=12")
    for scope in ({"tree_node_id": node}, {"session_id": restored}):
        with pytest.raises(ValueError, match="身份"):
            service.similarity_variants(**scope, group_id=3, limit=1)
    service.delete_search_node(node)
    with pytest.raises(ValueError):
        service.similarity_variants(tree_node_id=node)


def test_invalid_scopes_pages_and_non_representatives(service, recordings):
    token = search(service, recordings)
    for arguments in ({}, {"session_id": token, "tree_node_id": str(uuid.uuid4())}, {"session_id": "expired"},
                      {"tree_node_id": str(uuid.uuid4())}, *({"session_id": token, **kw} for kw in (
                          {"group_id": 2}, {"group_id": True}, {"group_id": 951}, {"limit": 0}, {"limit": 201},
                          {"limit": 1.5}, {"offset": -1}, {"offset": True}))):
        with pytest.raises(ValueError):
            service.similarity_variants(**arguments)
    for options in ({}, {"mode": "keyword", "referenceId": 1}, {"mode": "semantic"},
                    {"mode": "audio", "externalReference": {}}, {"mode": "audio", "referenceId": 1, "query": "text"}):
        snapshot = service.search_sessions.prepare([], {}, {}, {"mode": "audio"}, executed_options=options,
                                                   member_signatures=b"")
        service.search_sessions.publish(snapshot)
        with pytest.raises(ValueError):
            service.similarity_variants(session_id=snapshot.token)


def test_empty_audio_result(service, recordings):
    token = search(service, [])
    assert service.similarity_variants(session_id=token) == {"total": 0, "sourceTotal": 0, "offset": 0, "results": []}


def test_variant_key_only_removes_delimited_evidence_from_same_pack():
    from sfx_model_kit.similarity_variants import variant_key

    def key(name, lib="library", folder="Pack", **metadata):
        return variant_key(lib, "E:/fixture/" + folder + "/" + name, **metadata)

    hard = "CSCK CYMBAL Crash 1 Hit Hard Beater"
    soft = hard.replace("Hard", "Soft")
    assert key(hard + " Near.wav") is not None
    assert key(hard + " Near.wav") == key(hard + " Far.wav")
    assert key(soft + " Near.wav") == key(soft + " Far.wav") != key(hard + " Near.wav")
    assert key("COMAv_Cassette Tape bRFAr.wav") is None
    assert key("Door Close.wav") is None and key("Door Open.wav") is None
    assert key("Close Mic.wav") is None
    assert key("Door 01_short edit.wav") == key("Door 01_Edit_02.wav") != key("Door 02_short edit.wav")
    assert key(hard + " Far.wav", lib="other") != key(hard + " Near.wav")
    assert key(hard + " Far.wav", folder="Pack 2") != key(hard + " Near.wav")
    assert key(hard + " Far.wav", collection="B") != key(hard + " Near.wav", collection="A")
    assert key(hard + " Far.wav", vendor="B") != key(hard + " Near.wav", vendor="A")
    assert key(hard + " Far.flac") != key(hard + " Near.wav")


def test_medium_and_mid_need_same_family_distance_evidence_in_full_result(service):
    hard = "CSCK CYMBAL Crash 1 Hit Hard Beater"
    soft = hard.replace("Hard", "Soft")
    names = ["Reference", hard + " Medium", soft + " Mid", hard + " Far", hard + " Near",
             soft + " Near", soft + " Far", "Hit Medium", "Hit Hard", "Hit Soft",
             "Hit Far", "Roll Medium", "Roll Short Edit", "Tap Mid", "Tap Medium", "Tap bRFAr"]
    specs = [(i, name + ".wav", "lib", "pack", "A") for i, name in enumerate(names, 1)]
    specs.append((17, "Tap Near.wav", "lib", "other-pack", "A"))
    add_files(service, specs)
    token = search(service, [(i, i / 100) for i in range(2, 18)], "similarity-asc")
    groups = service.similarity_variants(session_id=token)
    assert groups["total"] == 12 and groups["sourceTotal"] == 16
    members = lambda rep: [r["file"]["id"] for r in service.similarity_variants(session_id=token, group_id=rep)["results"]]
    assert members(5) == [2, 4] and members(7) == [3, 6]
    assert all(not members(i) for i in range(8, 18))
    # A filtered result without Far/Near cannot borrow their evidence from the catalog.
    smaller = search(service, [(2, .9), (3, .8)])
    assert service.similarity_variants(session_id=smaller)["total"] == 2


def test_warm_projection_reads_live_records_and_respects_pack_changes(service, recordings, monkeypatch):
    from sfx_model_kit import similarity_variants as module

    token = search(service, recordings)
    original, builds = module._build_projection, []

    def observe(connection, rows):
        builds.append(len(rows))
        return original(connection, rows)

    monkeypatch.setattr(module, "_build_projection", observe)
    first = service.similarity_variants(session_id=token, limit=1)
    assert first["results"][0]["file"]["id"] == 3 and first["results"][0]["variantCount"] == 4
    with connect(service.database) as connection:
        connection.execute("INSERT INTO favorites(file_id) VALUES(3)")
    warm = service.similarity_variants(session_id=token, limit=1)
    assert warm["results"][0]["file"]["favorite"] and builds == [len(recordings)]
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET collection='different' WHERE file_id=12")
    newer = service.similarity_variants(session_id=token, limit=1)
    assert newer["results"][0]["variantCount"] == 3 and builds == [len(recordings)] * 2


def test_cache_limits_entries_and_skips_oversized_results(service, recordings, monkeypatch):
    cache = service.variant_projection_cache
    monkeypatch.setattr(cache, "max_entries", 1)
    for sort in ("similarity-asc", "similarity-desc"):
        service.similarity_variants(session_id=search(service, recordings, sort))
    assert len(cache.entries) == 1
    before = list(cache.entries)
    monkeypatch.setattr(cache, "max_rows", 1)
    service.similarity_variants(session_id=search(service, recordings))
    assert list(cache.entries) == before


def test_large_compact_projections_reuse_with_a_total_memory_budget(monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from sfx_model_kit import similarity_variants as module

    builds = []
    monkeypatch.setattr(module, "trusted_search_revision", lambda _: b"current")
    def project(_, rows):
        builds.append(len(rows))
        return module._Projection(np.arange(len(rows)), {})
    monkeypatch.setattr(module, "_build_projection", project)
    cache = module.VariantProjectionCache(max_bytes=650_000)
    first = SimpleNamespace(rows=range(60_000), binding="one")
    second = SimpleNamespace(rows=range(60_000), binding="two")
    cache.project(None, first)
    cache.project(None, first)
    cache.project(None, second)
    assert len(cache.entries) == 1
    cache.project(None, first)
    assert builds == [60_000, 60_000, 60_000]

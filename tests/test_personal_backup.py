import json
import sqlite3
from pathlib import Path

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest


@pytest.fixture
def make_service(tmp_path):
    instances = []

    def create(name="original", root=None, offset=0):
        data = tmp_path / name
        data.mkdir()
        source = root or tmp_path / "audio"
        source.mkdir(exist_ok=True)
        with sqlite3.connect(data / "app.sqlite3") as connection:
            connection.executescript((Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
            connection.execute("INSERT INTO libraries VALUES(?,?,?,'ready',2,0,'now','now')", (name, name, str(source)))
            for number in (1, 2):
                audio = source / f"tone-{number}.wav"
                audio.write_bytes(b"source audio must not change")
                connection.execute("INSERT INTO audio_files VALUES(?,?,?,?,?,?,?, ?,0,1,'now')", (offset + number, name, str(audio), audio.name, audio.stem, "wav", str(source), audio.stat().st_size))
        service = DesktopService(data, tmp_path / "models")
        instances.append(service)
        return service

    yield create
    for instance in instances:
        instance.close()


def populate(service):
    service.organization.batch_annotate([1, 2], add_tags=["金属"], favorite=True, note="候选")
    parent = service.organization.save_collection("项目", "folder")
    playlist = service.organization.save_collection("音效", "playlist", parent_id=parent["id"])
    service.organization.edit_playlist(playlist["id"], playlist["revision"], add_ids=[2, 1])
    service.organization.save_search("收藏的门", {"query": "door", "filters": {"playlistId": playlist["id"], "libraryId": "original"}, "mode": "audio", "referenceId": 2})
    service.organization.favorite_library("original", True)
    saved = service.studio.save({"name": "分层", "layers": [{"fileId": 1, "offset": .5}]})
    service.studio.presets(name="滤波", effects=[{"type": "lowpass", "frequency": 2000}])
    with connect(service.database) as connection:
        connection.execute("INSERT INTO app_settings VALUES('uiScale','1.25','now')")
    return parent, playlist, saved


def test_external_reference_vector_survives_backup_without_copying_source_audio(make_service, tmp_path):
    from test_external_reference import reference
    source = make_service()
    descriptor = reference()
    source.organization.save_search("外部参考", {"mode": "audio", "externalReference": descriptor, "personalizationMode": "demote"})
    backup = export(source, tmp_path)
    target = make_service("target", root=tmp_path / "other-audio", offset=100)
    preview = target.personal_backup.preview(backup["path"])
    assert preview["canRestore"] and not preview["missing"]
    target.personal_backup.restore(preview["token"], confirmed=True)
    restored = target.organization.summary()["savedSearches"][0]["options"]
    assert restored["externalReference"] == descriptor
    assert restored["personalizationMode"] == "demote"
    assert set(descriptor) == {"version", "fileName", "sha256", "modelSha256", "embeddingSpaceId", "preprocessing", "durationSeconds", "embedding"}


def export(service, tmp_path):
    return service.dispatch("export_personal_backup", {"destination": str(tmp_path / "backups")})


def test_backup_roundtrip_remaps_ids_roots_and_preserves_offline_references(make_service, tmp_path):
    source = make_service()
    parent, playlist, project = populate(source)
    backup = export(source, tmp_path)
    target = make_service("target", root=tmp_path / "moved-audio", offset=100)
    with connect(target.database) as connection:
        connection.execute("UPDATE audio_files SET available=0")
    before_audio = {str(path): digest(path) for path in (tmp_path / "moved-audio").glob("*.wav")}
    preview = target.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "replace", "library_map": {"original": "target"}})
    assert preview["canRestore"] and not preview["missing"]
    assert target.organization.summary()["collections"] == []
    restored = target.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert Path(restored["recoveryPath"]).is_file()
    assert [item["id"] for item in target.organization.playlist_items(playlist["id"])["items"]] == [102, 101]
    assert target.detail(101)["tags"] == ["金属"] and target.detail(101)["favoriteNote"] == "候选"
    assert not target.detail(101)["available"]
    options = target.organization.summary()["savedSearches"][0]["options"]
    assert options["referenceId"] == 102 and options["filters"]["libraryId"] == "target"
    assert target.studio.load(project["id"])["project"]["layers"][0]["fileId"] == 101
    assert target.studio.presets()[0]["name"] == "滤波"
    with connect(target.database) as connection:
        assert connection.execute("SELECT value_json FROM app_settings WHERE key='uiScale'").fetchone()[0] == "1.25"
        assert connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 2
    assert before_audio == {str(path): digest(path) for path in (tmp_path / "moved-audio").glob("*.wav")}
    retry = target.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert retry["alreadyApplied"] and retry["recoveryPath"] == restored["recoveryPath"]


def test_merge_keeps_conflicts_and_replace_is_reversible(make_service, tmp_path):
    service = make_service()
    parent, playlist, project = populate(service)
    backup = export(service, tmp_path)
    unchanged = service.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "merge"})
    assert not any(unchanged["conflicts"].values())
    service.organization.batch_annotate([1], add_tags=["新标签"], note="当前备注")
    current = service.studio.load(project["id"])
    current["project"]["name"] = "新项目名"
    service.studio.save(current["project"], project["id"], current["revision"])
    preview = service.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "merge"})
    assert preview["conflicts"]["favorites"] == 1 and preview["canRestore"]
    service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert service.detail(1)["favoriteNote"] == "当前备注"
    assert service.detail(1)["tags"] == ["新标签", "金属"]
    assert service.studio.load(project["id"])["project"]["name"] == "新项目名"
    preview = service.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "replace"})
    result = service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert service.detail(1)["favoriteNote"] == "候选"
    assert service.studio.load(project["id"])["revision"] > current["revision"] + 1
    recovery = service.dispatch("preview_personal_restore", {"path": result["recoveryPath"], "mode": "replace"})
    service.dispatch("restore_personal_backup", {"token": recovery["token"], "confirmed": True})
    assert service.detail(1)["favoriteNote"] == "当前备注"


def test_missing_or_changed_audio_blocks_restore_without_writes(make_service, tmp_path):
    source = make_service()
    populate(source)
    backup = export(source, tmp_path)
    target = make_service("target", offset=100)
    with connect(target.database) as connection:
        connection.execute("UPDATE audio_files SET size_bytes=999 WHERE id=102")
    preview = target.dispatch("preview_personal_restore", {"path": backup["path"]})
    assert not preview["canRestore"] and preview["missingCount"] == 1
    with pytest.raises(ValueError):
        target.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert target.organization.summary()["collections"] == []


def test_restore_rejects_stale_preview_or_unconfirmed_request(make_service, tmp_path):
    service = make_service()
    populate(service)
    backup = export(service, tmp_path)
    preview = service.dispatch("preview_personal_restore", {"path": backup["path"]})
    with pytest.raises(ValueError):
        service.dispatch("restore_personal_backup", {"token": preview["token"]})
    service.organization.batch_annotate([1], note="预览后新修改")
    with pytest.raises(ValueError, match="变化|重新预览"):
        service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert service.detail(1)["favoriteNote"] == "预览后新修改"


def test_restore_rolls_back_and_keeps_recovery_if_write_fails(make_service, tmp_path):
    service = make_service()
    populate(service)
    backup = export(service, tmp_path)
    service.organization.batch_annotate([1], note="必须保留")
    preview = service.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "replace"})
    with connect(service.database) as connection:
        connection.execute("CREATE TRIGGER reject_backup_tags BEFORE INSERT ON file_tags BEGIN SELECT RAISE(ABORT,'injected failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    assert service.detail(1)["favoriteNote"] == "必须保留"
    assert list((service.data_root / "backups").glob("*.sfxbackup"))


def test_backup_publication_is_collision_safe_and_checksum_is_verified(make_service, tmp_path):
    service = make_service()
    populate(service)
    first, second = export(service, tmp_path), export(service, tmp_path)
    assert first["path"] != second["path"]
    payload = json.loads(Path(first["path"]).read_text(encoding="utf-8"))
    payload["payload"]["favorites"][0]["note"] = "tampered"
    Path(first["path"]).write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="校验"):
        service.dispatch("preview_personal_restore", {"path": first["path"]})
    assert service.dispatch("preview_personal_restore", {"path": second["path"]})["canRestore"]


@pytest.mark.parametrize("damage", ["cycle", "duplicate", "unknown_table", "foreign_reference", "bad_effect", "nonfinite"])
def test_restore_validates_payload_even_with_recomputed_checksum(make_service, tmp_path, damage):
    from sfx_model_kit.personal_backup import checksum
    service = make_service()
    populate(service)
    backup = export(service, tmp_path)
    envelope = json.loads(Path(backup["path"]).read_text(encoding="utf-8"))
    payload = envelope["payload"]
    if damage == "cycle":
        payload["collections"][0]["parent_id"] = payload["collections"][0]["id"]
    elif damage == "duplicate":
        payload["favorites"].append(payload["favorites"][0])
    elif damage == "unknown_table":
        payload["audio_files"] = []
    elif damage == "foreign_reference":
        payload["favorites"][0]["file_id"] = 99999
    elif damage == "bad_effect":
        payload["effect_presets"][0]["effects_json"] = '[{"type":"execute"}]'
    elif damage == "nonfinite":
        payload["app_settings"][0]["value_json"] = '{"scale":1e999}'
    envelope["sha256"] = checksum(payload)
    Path(backup["path"]).write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(ValueError):
        service.dispatch("preview_personal_restore", {"path": backup["path"]})
    assert service.detail(1)["favoriteNote"] == "候选"


def test_backup_cannot_write_into_source_library(make_service, tmp_path):
    service = make_service()
    populate(service)
    with pytest.raises(ValueError, match="源音频库之外"):
        service.dispatch("export_personal_backup", {"destination": str(tmp_path / "audio" / "backups")})
    assert not (tmp_path / "audio" / "backups").exists()


def test_export_does_not_resolve_or_probe_source_audio_roots(make_service, tmp_path, monkeypatch):
    service = make_service()
    populate(service)
    original_resolve = Path.resolve

    def guarded_resolve(path, *args, **kwargs):
        if path == tmp_path / "audio":
            raise AssertionError("Source root must not be probed during record backup")
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", guarded_resolve)
    assert Path(export(service, tmp_path)["path"]).is_file()


def test_restore_blocks_many_to_one_file_identity_mapping(make_service, tmp_path):
    service = make_service()
    populate(service)
    with connect(service.database) as connection:
        root = tmp_path / "second-audio"
        connection.execute("INSERT INTO libraries VALUES('second','second',?,'ready',1,0,'now','now')", (str(root),))
        size = connection.execute("SELECT size_bytes FROM audio_files WHERE id=1").fetchone()[0]
        connection.execute("INSERT INTO audio_files VALUES(3,'second',?,'tone-1.wav','tone-1','wav',?,?,0,1,'now')", (str(root / "tone-1.wav"), str(root), size))
    service.organization.batch_annotate([3], favorite=True, note="另一个库的不同备注")
    backup = export(service, tmp_path)
    target = make_service("target", root=tmp_path / "merged-audio", offset=100)
    preview = target.dispatch("preview_personal_restore", {"path": backup["path"], "library_map": {"original": "target", "second": "target"}})
    assert not preview["canRestore"] and preview["missingCount"] >= 2
    assert any("多对一" in item["reason"] for item in preview["missing"])
    assert target.organization.summary()["collections"] == []


@pytest.mark.parametrize("kind", ["collection", "project"])
def test_deleted_then_restored_record_never_reuses_old_revision(make_service, tmp_path, kind):
    service = make_service()
    empty = export(service, tmp_path)
    parent, playlist, project = populate(service)
    old_backup = export(service, tmp_path)
    stale_revision = 2
    if kind == "collection":
        service.organization.save_collection("改名", "folder", collection_id=parent["id"], expected_revision=1)
    else:
        service.studio.save({"name": "改名", "layers": []}, project["id"], expected_revision=1)
    preview = service.dispatch("preview_personal_restore", {"path": empty["path"], "mode": "replace"})
    service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    preview = service.dispatch("preview_personal_restore", {"path": old_backup["path"], "mode": "replace"})
    service.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    if kind == "collection":
        restored = next(row for row in service.organization.summary()["collections"] if row["id"] == parent["id"])
        assert restored["revision"] > stale_revision
        with pytest.raises(ValueError):
            service.organization.save_collection("陈旧覆盖", "folder", collection_id=parent["id"], expected_revision=stale_revision)
    else:
        assert service.studio.load(project["id"])["revision"] > stale_revision
        with pytest.raises(ValueError):
            service.studio.save({"name": "陈旧覆盖", "layers": []}, project["id"], expected_revision=stale_revision)


@pytest.mark.parametrize("damage", ["missing_effects", "object_name"])
def test_backup_rejects_noncanonical_project_json_before_restore(make_service, tmp_path, damage):
    from sfx_model_kit.personal_backup import checksum
    service = make_service()
    populate(service)
    backup = export(service, tmp_path)
    envelope = json.loads(Path(backup["path"]).read_text(encoding="utf-8"))
    project = json.loads(envelope["payload"]["layer_projects"][0]["project_json"])
    if damage == "missing_effects":
        del project["layers"][0]["effects"]
    else:
        project["layers"][0]["name"] = {"unexpected": "object"}
    envelope["payload"]["layer_projects"][0]["project_json"] = json.dumps(project)
    envelope["sha256"] = checksum(envelope["payload"])
    Path(backup["path"]).write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(ValueError):
        service.dispatch("preview_personal_restore", {"path": backup["path"]})

import copy
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit.desktop_store import connect, digest
from sfx_model_kit.studio import validate_project
from test_desktop_service import service
from test_desktop_store import fixture_store


@pytest.fixture
def studio(service, tmp_path):
    samples = np.arange(24000) / 48000
    source = tmp_path / "tone.wav"
    sf.write(source, .2 * np.sin(2 * np.pi * 440 * samples), 48000, subtype="FLOAT")
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET path=? WHERE file_name='metal.wav'", (str(source),))
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
    service.studio.test_project = {"name": "Test mix", "tail": .1, "layers": [{"id": "tone", "fileId": file_id, "offset": .1, "trimEnd": .3}]}
    yield service.studio
    service.close()


@pytest.mark.parametrize("change", [
    {"sampleRate": 48000.5}, {"bitDepth": 24.2}, {"seed": 1.5},
    {"layers": [{"fileId": 1, "effects": [None]}]},
    {"layers": [{"fileId": 1, "automation": None}]},
])
def test_invalid_project_rejected_without_silent_coercion(change):
    with pytest.raises(ValueError):
        validate_project(change)


def test_project_revision_preserves_newer_edit_and_preset(studio):
    saved = studio.save(studio.test_project)
    changed = copy.deepcopy(saved["project"])
    changed["name"] = "New name"
    latest = studio.save(changed, saved["id"], saved["revision"])
    with pytest.raises(ValueError, match="其他窗口"):
        studio.save(saved["project"], saved["id"], saved["revision"])
    assert studio.load(saved["id"]) == latest
    presets = studio.presets("Warm", [{"type": "lowpass", "frequency": 3000}])
    assert presets[0]["effects"][0]["frequency"] == 3000


def test_delete_project_only_definition_and_checks_revision(studio, tmp_path):
    saved = studio.save(studio.test_project)
    source = studio.service.file_path(saved["project"]["layers"][0]["fileId"])
    original = digest(source)
    output = tmp_path / "retained-output.wav"
    output.write_bytes(b"rendered audio")
    with connect(studio.service.database) as connection:
        connection.execute("INSERT INTO render_jobs VALUES(?,?,'completed','{}',?,NULL,'now','now')",
                           ("retained-job", saved["id"], '{"outputs": []}'))
    with pytest.raises(ValueError, match="revision"):
        studio.delete_project(saved["id"], saved["revision"] + 1)
    assert studio.load(saved["id"]) == saved
    studio.delete_project(saved["id"], saved["revision"])
    assert studio.list_projects() == []
    assert digest(source) == original
    assert output.read_bytes() == b"rendered audio"
    assert studio.history()[0]["id"] == "retained-job"
    with pytest.raises(ValueError):
        studio.delete_project(saved["id"], saved["revision"])


@pytest.mark.parametrize("state", ["running", "cancelling"])
def test_delete_running_project_rejected(studio, state):
    saved = studio.save(studio.test_project)
    with connect(studio.service.database) as connection:
        connection.execute("INSERT INTO render_jobs VALUES(?,?,?,'{}',NULL,NULL,'now','now')", ("active", saved["id"], state))
    with pytest.raises(ValueError, match="渲染"):
        studio.delete_project(saved["id"], saved["revision"])
    assert studio.load(saved["id"]) == saved


def test_delete_effect_preset_checks_revision_and_preserves_project(studio):
    first = studio.presets("Warm", [{"type": "lowpass"}])[0]
    latest = studio.presets("Warm", [{"type": "highpass"}])[0]
    saved = studio.save(studio.test_project)
    with pytest.raises(ValueError, match="revision"):
        studio.delete_effect_preset("Warm", first["revision"])
    assert studio.presets() == [latest]
    assert studio.delete_effect_preset("Warm", latest["revision"]) == []
    assert studio.load(saved["id"]) == saved


def test_recreated_preset_rejects_old_delete_token(studio):
    old = studio.presets("Warm", [])[0]
    studio.delete_effect_preset("Warm", old["revision"])
    recreated = studio.presets("Warm", [])[0]
    assert recreated["revision"] != old["revision"]
    with pytest.raises(ValueError, match="revision"):
        studio.delete_effect_preset("Warm", old["revision"])
    assert studio.presets() == [recreated]


def test_deleted_project_id_cannot_restart_revision_counter(studio):
    saved = studio.save(studio.test_project)
    studio.delete_project(saved["id"], saved["revision"])
    with pytest.raises(ValueError, match="revision"):
        studio.save(studio.test_project, saved["id"], 0)


def test_backup_restore_refreshes_preset_delete_token(studio, tmp_path):
    old = studio.presets("Warm", [])[0]
    backup = studio.service.personal_backup.export(str(tmp_path / "backups"))
    preview = studio.service.personal_backup.preview(backup["path"], mode="replace")
    studio.service.personal_backup.restore(preview["token"], confirmed=True)
    restored = studio.presets()[0]
    assert restored["revision"] != old["revision"]
    with pytest.raises(ValueError, match="revision"):
        studio.delete_effect_preset("Warm", old["revision"])
    assert studio.delete_effect_preset("Warm", restored["revision"]) == []


@pytest.mark.parametrize("format,sample_rate", [("mp3", 96000), ("aac", 192000)])
def test_compressed_export_rejects_unsupported_rate_instead_of_silent_resampling(studio, format, sample_rate):
    project = {**studio.test_project, "sampleRate": sample_rate}
    saved = studio.save(project)
    with pytest.raises(ValueError, match="采样率"):
        studio.prepare(saved["id"], saved["revision"], format, False, None)


@pytest.mark.parametrize("format", ["wav", "flac", "mp3", "aac"])
def test_real_render_formats_offsets_and_source_preservation(studio, format):
    saved = studio.save(studio.test_project)
    source = studio.service.file_path(saved["project"]["layers"][0]["fileId"])
    before = digest(source)
    rendered = studio.render(saved["id"], saved["revision"], format=format, stems=True)
    assert len(rendered["outputs"]) == 2
    assert rendered["duration"] == pytest.approx(.5, abs=.005)
    audio, sample_rate = sf.read(rendered["previewPath"], always_2d=True)
    assert sample_rate == 48000 and audio.shape[1] == 2
    assert np.max(np.abs(audio[:4500])) == 0
    assert .05 < rendered["peak"] < .3
    assert before == digest(source)
    assert all(Path(output["path"]).is_file() and digest(Path(output["path"])) == output["sha256"] for output in rendered["outputs"])
    again = studio.render(saved["id"], saved["revision"], format=format)
    assert again["outputs"][0]["path"] != rendered["outputs"][0]["path"]
    assert studio.history()[0]["state"] == "completed"


def test_zero_wet_reverb_is_transparent(studio):
    dry = studio.save(studio.test_project)
    dry_render = studio.render(dry["id"], dry["revision"])
    wet_project = copy.deepcopy(dry["project"])
    wet_project["layers"][0]["effects"] = [{"type": "reverb", "mix": 0}]
    wet = studio.save(wet_project)
    wet_render = studio.render(wet["id"], wet["revision"])
    np.testing.assert_allclose(sf.read(dry_render["previewPath"])[0], sf.read(wet_render["previewPath"])[0], atol=1e-6)


def test_stems_obey_output_channels_master_gain_and_headroom(studio):
    project = copy.deepcopy(studio.test_project)
    project.update(channels=1, masterGainDb=-24)
    project["layers"][0]["gainDb"] = 24
    saved = studio.save(project)
    result = studio.render(saved["id"], saved["revision"], stems=True)
    stem_audio, _ = sf.read(result["outputs"][1]["path"], always_2d=True)
    assert stem_audio.shape[1] == 1
    assert .05 < np.max(np.abs(stem_audio)) < .3


def test_all_effects_reverse_pitch_loops_and_automation_render(studio):
    project = copy.deepcopy(studio.test_project)
    project["layers"][0].update(reverse=True, loops=2, speed=2, pitch=7,
        effects=[{"type": kind} for kind in ("adsr", "lowpass", "highpass", "eq", "distortion", "reverb", "distance", "random")],
        automation={"gainDb": [[0, -6], [.2, 0]], "pan": [[0, -1], [.3, 1]]})
    saved = studio.save(project)
    result = studio.render(saved["id"], saved["revision"])
    assert result["peak"] > 0
    assert result["duration"] == pytest.approx(.5, abs=.005)


def test_multilayer_sum_mute_solo_and_clipping_guard(studio):
    original = studio.save(studio.test_project)
    baseline = studio.render(original["id"], original["revision"])
    project = copy.deepcopy(original["project"])
    second = {**copy.deepcopy(project["layers"][0]), "id": "second"}
    muted = {**copy.deepcopy(second), "id": "muted", "mute": True, "gainDb": 24}
    project["layers"].extend([second, muted])
    combined = studio.save(project)
    result = studio.render(combined["id"], combined["revision"])
    assert result["peak"] == pytest.approx(baseline["peak"] * 2, rel=1e-5)
    project["layers"][0]["solo"] = True
    solo = studio.save(project)
    assert studio.render(solo["id"], solo["revision"])["peak"] == pytest.approx(baseline["peak"], rel=1e-5)
    project["layers"][0]["gainDb"] = 24
    clipped = studio.save(project)
    with pytest.raises(ValueError, match="峰值"):
        studio.render(clipped["id"], clipped["revision"])
    assert studio.history()[0]["state"] == "failed"
    assert studio.history()[0]["result"]["outputs"] == []
    project["limiter"] = True
    limited = studio.save(project)
    assert studio.render(limited["id"], limited["revision"])["peak"] <= .981


def test_background_job_freezes_revision_and_cancels_without_blocking_service(studio, monkeypatch):
    saved = studio.save(studio.test_project)
    entered = threading.Event()
    release = threading.Event()
    original = studio.service.file_path

    def delayed(file_id):
        entered.set()
        release.wait(5)
        return original(file_id)

    monkeypatch.setattr(studio.service, "file_path", delayed)
    started = studio.service.dispatch("render_project", {"project_id": saved["id"], "expected_revision": saved["revision"]})
    assert "jobId" in started and "outputs" not in started
    assert entered.wait(2)
    assert studio.service.dispatch("health", {})["files"] == 3
    with pytest.raises(ValueError, match="渲染"):
        studio.start(saved["id"], saved["revision"])
    studio.cancel(started["jobId"])
    release.set()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and studio.history()[0]["state"] in ("running", "cancelling"):
        time.sleep(.05)
    assert studio.history()[0]["state"] == "cancelled"
    assert not list((studio.service.data_root / "exports").glob("*_render*.wav"))

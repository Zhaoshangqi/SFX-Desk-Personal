import importlib.util
import json
from pathlib import Path
import zipfile
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/package-clean-portable.py"


@pytest.fixture
def packager():
    assert SCRIPT.is_file(), "Clean portable assembler is not implemented"
    spec = importlib.util.spec_from_file_location("clean_portable_package", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def inputs(tmp_path, packager):
    source = tmp_path / "source"
    paths = {name: source / name for name in ("worker", "models", "webview")}
    for path in paths.values():
        path.mkdir(parents=True)
    files = [source / "app.exe", source / "readme.md", source / "license.md",
             paths["worker"] / "sfx-worker.exe", paths["worker"] / "_internal/python311.dll",
             paths["webview"] / "msedgewebview2.exe", paths["webview"] / "msedge.dll",
             paths["webview"] / "icudtl.dat", paths["webview"] / "resources.pak"]
    files.extend(paths["models"] / name for name in packager.MODEL_FILES)
    files.extend(paths["worker"] / "_internal" / name for name in packager.APP_LOCAL_CRT)
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic runtime fixture")
    (paths["models"] / "manifest.json").write_text(json.dumps({"path": "E:\\author\\private"}))
    (paths["models"] / "seed_components.json").write_text("obsolete")
    (source / "data-location.json").write_text("private profile")
    return {"app": source / "app.exe", **paths, "readme": source / "readme.md", "license_notes": source / "license.md",
            "worker_inventory": {path.relative_to(paths["worker"]).as_posix() for path in paths["worker"].rglob("*") if path.is_file()},
            "webview_inventory": {path.relative_to(paths["webview"]).as_posix(): {"bytes": path.stat().st_size, "sha256": packager.digest(path)}
                                  for path in paths["webview"].rglob("*") if path.is_file()},
            "destination": tmp_path / "output/SFX Desk Personal", "runtime_version": "153.0.4234.32"}


def test_assembly_contains_only_runtime_and_relative_manifest(packager, inputs):
    result = packager.assemble(**inputs)
    root = inputs["destination"]
    assert not (root / "data").exists()
    assert not (root / "data-location.json").exists()
    assert not (root / "resources/models/seed_components.json").exists()
    assert (root / "resources/models/manifest.json").exists()
    assert (root / "SFX Desk Personal.exe").is_file()
    assert (root / "resources/worker/_internal/python311.dll").is_file()
    assert (root / "resources/webview2/msedgewebview2.exe").is_file()
    assert all((root / name).is_file() for name in packager.APP_LOCAL_CRT)
    assert result["profileIncluded"] is False
    assert all(not Path(item["path"]).is_absolute() and "\\" not in item["path"] for item in result["files"])
    assert "author" not in json.dumps(result)
    packager.verify(root)


def test_generated_model_manifest_satisfies_real_indexer_contract(packager, inputs):
    from sfx_model_kit.desktop_store import verify_models

    packager.assemble(**inputs)
    models = inputs["destination"] / "resources/models"
    manifest = json.loads((models / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["embedding_space_id"] == "clap-lora-v3"
    assert {entry["relative_path"] for entry in manifest["files"]} == set(packager.MODEL_FILES)
    assert "author" not in json.dumps(manifest) and "source_root" not in manifest
    assert verify_models(models) == {name: packager.digest(models / name) for name in packager.MODEL_FILES}
    (models / packager.MODEL_FILES[0]).write_bytes(b"tampered encoder")
    with pytest.raises(ValueError, match="Model hash mismatch"):
        verify_models(models)


def test_existing_destination_is_never_overwritten(packager, inputs):
    root = inputs["destination"]
    root.mkdir(parents=True)
    sentinel = root / "data-location.json"
    sentinel.write_text("preserve")
    with pytest.raises(FileExistsError):
        packager.assemble(**inputs)
    assert sentinel.read_text() == "preserve"


def test_missing_required_model_fails_before_destination_created(packager, inputs):
    (inputs["models"] / packager.MODEL_FILES[0]).unlink()
    with pytest.raises(FileNotFoundError):
        packager.assemble(**inputs)
    assert not inputs["destination"].exists()


@pytest.mark.parametrize("name", ["personal.sqlite3", ".env", "worker.log", "api-key.pem"])
def test_worker_personal_state_is_rejected(packager, inputs, name):
    (inputs["worker"] / name).write_text("private")
    with pytest.raises(ValueError, match="state|private"):
        packager.assemble(**inputs)
    assert not inputs["destination"].exists()


def test_manifest_detects_modified_and_extra_files(packager, inputs):
    packager.assemble(**inputs)
    root = inputs["destination"]
    (root / "SFX Desk Personal.exe").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="mismatch"):
        packager.verify(root)


def test_nested_unlisted_manifest_is_not_ignored(packager, inputs):
    packager.assemble(**inputs)
    root = inputs["destination"]
    (root / "resources/package-manifest.json").write_text("unexpected state")
    with pytest.raises(ValueError, match="mismatch"):
        packager.verify(root)


@pytest.mark.parametrize("name", ["data/search-history.json", "exports/voice.wav", "app.sqlite3-wal", "Preferences", "unlisted.json"])
def test_unlisted_runtime_payload_is_never_packaged(packager, inputs, name):
    extra = inputs["webview"] / name
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("private")
    with pytest.raises(ValueError, match="state|private|inventory"):
        packager.assemble(**inputs)
    assert not inputs["destination"].exists()


def test_junction_ancestor_is_rejected(packager, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(target)], capture_output=True)
    assert result.returncode == 0, result.stderr
    try:
        with pytest.raises(ValueError, match="Reparse"):
            packager.ordinary_path(junction / "output")
    finally:
        junction.rmdir()


def test_archive_checks_actual_bytes_and_does_not_publish_bad_zip(packager, inputs, tmp_path, monkeypatch):
    packager.assemble(**inputs)
    root = inputs["destination"]
    real_verify = packager.verify

    def verify_then_change(directory):
        result = real_verify(directory)
        (root / "SFX Desk Personal.exe").write_bytes(b"changed while archiving")
        return result

    monkeypatch.setattr(packager, "verify", verify_then_change)
    destination = tmp_path / "bad.zip"
    with pytest.raises(ValueError, match="mismatch"):
        packager.archive(root, destination)
    assert not destination.exists()
    assert not destination.with_suffix(".zip.sha256").exists()


def test_unicode_archive_basename_has_utf8_checksum(packager, inputs, tmp_path):
    packager.assemble(**inputs)
    destination = tmp_path / "纯净版.zip"
    packager.archive(inputs["destination"], destination)
    assert destination.name in destination.with_suffix(".zip.sha256").read_text(encoding="utf-8")


def test_zip_is_fresh_has_one_root_and_matches_manifest(packager, inputs, tmp_path):
    packager.assemble(**inputs)
    archive = tmp_path / "clean.zip"
    packager.archive(inputs["destination"], archive)
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.testzip() is None
        assert all(name.startswith("SFX Desk Personal/") for name in zipped.namelist())
        assert not any("data-location" in name for name in zipped.namelist())
    with pytest.raises(FileExistsError):
        packager.archive(inputs["destination"], archive)


def test_used_package_cannot_be_archived_as_clean(packager, inputs, tmp_path):
    packager.assemble(**inputs)
    data = inputs["destination"] / "data"
    data.mkdir()
    (data / "app.sqlite3").write_text("user data")
    with pytest.raises(ValueError, match="mismatch|state|clean"):
        packager.archive(inputs["destination"], tmp_path / "unsafe.zip")


def test_portable_feature_build_is_explicit_and_rejects_profile_binding():
    text = (SCRIPT.parent / "build-personal.ps1").read_text()
    assert "[switch]$CleanPortable" in text
    assert "custom-protocol,portable-distribution" in text
    assert "$CleanPortable -and $PSBoundParameters.ContainsKey('DataRoot')" in text


@pytest.mark.parametrize("same_size", [False, True])
def test_assembly_rejects_modified_official_runtime(packager, inputs, same_size):
    runtime = inputs["webview"] / "msedge.dll"
    runtime.write_bytes(b"X" * runtime.stat().st_size if same_size else b"stale runtime")

    with pytest.raises(ValueError, match="WebView2.*mismatch"):
        packager.assemble(**inputs)

    assert not inputs["destination"].exists()


def test_assembly_rejects_runtime_changed_during_copy(packager, inputs, monkeypatch):
    original_copy = packager.shutil.copy2

    def changed_copy(source, destination, *args, **kwargs):
        result = original_copy(source, destination, *args, **kwargs)
        if Path(source) == inputs["webview"] / "msedge.dll":
            Path(destination).write_bytes(b"X" * Path(destination).stat().st_size)
        return result

    monkeypatch.setattr(packager.shutil, "copy2", changed_copy)

    with pytest.raises(ValueError, match="WebView2.*mismatch"):
        packager.assemble(**inputs)

    assert not (inputs["destination"] / packager.MANIFEST).exists()


@pytest.fixture
def cabinet_cli(packager, inputs, tmp_path, monkeypatch):
    cabinet = tmp_path / "official runtime.cab"
    prefix = f"Microsoft.WebView2.FixedVersionRuntime.{inputs['runtime_version']}.x64/"
    with zipfile.ZipFile(cabinet, "x") as archive:
        for name in inputs["webview_inventory"]:
            archive.write(inputs["webview"] / name, prefix + name)
    toc = tmp_path / "COLLECT-00.toc"
    entries = []
    for name in inputs["worker_inventory"]:
        internal = name.startswith("_internal/")
        entries.append((name[len("_internal/"):] if internal else name,
                        str(inputs["worker"] / name), "BINARY" if internal else "EXECUTABLE"))
    toc.write_text(repr((entries,)), encoding="utf-8")
    arguments = [str(SCRIPT)]
    for name in ("app", "worker", "models", "webview", "destination", "readme", "license_notes", "runtime_version"):
        arguments.extend(["--" + name.replace("_", "-"), str(inputs[name])])
    arguments.extend(["--worker-toc", str(toc), "--webview-cab", str(cabinet),
                      "--webview-sha256", packager.digest(cabinet)])
    monkeypatch.setattr(sys, "argv", arguments)
    extraction_roots = []

    def cabinet_tar(command, **kwargs):
        with zipfile.ZipFile(command[2]) as archive:
            if command[1] == "-tf":
                return subprocess.CompletedProcess(command, 0, stdout="\n".join(archive.namelist()))
            assert command[1] == "-xf"
            assert command[3] == "-C"
            extraction_root = Path(command[4])
            assert extraction_root.drive.lower() == "e:"
            assert extraction_root.is_relative_to(tmp_path)
            assert extraction_root != inputs["webview"]
            extraction_roots.append(extraction_root)
            archive.extractall(extraction_root)
            return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(packager.subprocess, "run", cabinet_tar)
    return cabinet, prefix, extraction_roots


def test_cli_derives_runtime_bytes_from_fresh_cab_extraction(packager, inputs, cabinet_cli):
    packager.main()

    assert len(cabinet_cli[2]) == 1
    assert not cabinet_cli[2][0].exists()
    packager.verify(inputs["destination"])


def test_cli_rejects_changed_runtime_with_valid_cab(packager, inputs, cabinet_cli):
    runtime = inputs["webview"] / "msedge.dll"
    runtime.write_bytes(b"X" * runtime.stat().st_size)

    with pytest.raises(ValueError, match="WebView2.*mismatch"):
        packager.main()

    assert not inputs["destination"].exists()
    assert len(cabinet_cli[2]) == 1
    assert not cabinet_cli[2][0].exists()


def test_cli_rejects_wrong_cab_checksum_before_extraction(packager, inputs, cabinet_cli, monkeypatch):
    monkeypatch.setattr(sys, "argv", [*sys.argv[:-1], "0" * 64])

    with pytest.raises(ValueError, match="archive checksum mismatch"):
        packager.main()

    assert not inputs["destination"].exists()
    assert not cabinet_cli[2]


def test_cli_rejects_cab_traversal_before_extraction(packager, inputs, cabinet_cli, monkeypatch):
    cabinet, prefix, extraction_roots = cabinet_cli
    with zipfile.ZipFile(cabinet, "a") as archive:
        archive.writestr(prefix + "../escaped.dll", b"unexpected")
    monkeypatch.setattr(sys, "argv", [*sys.argv[:-1], packager.digest(cabinet)])

    with pytest.raises(ValueError, match="Invalid.*archive path"):
        packager.main()

    assert not inputs["destination"].exists()
    assert not extraction_roots


def test_verified_embedded_browser_runtime_dlls_are_not_profile_state(packager, inputs):
    for architecture in ("x64", "x86"):
        name = f"EBWebView/{architecture}/EmbeddedBrowserWebView.dll"
        runtime = inputs["webview"] / name
        runtime.parent.mkdir(parents=True)
        runtime.write_bytes(b"official embedded browser runtime fixture")
        inputs["webview_inventory"][name] = {"bytes": runtime.stat().st_size, "sha256": packager.digest(runtime)}

    packager.assemble(**inputs)

    packager.verify(inputs["destination"])


@pytest.mark.parametrize("name", ["EBWebView/Default/Preferences", "EBWebView/x64/user.wav",
                                  "resources/webview2/EBWebView/Default/Cookies", "other/EBWebView/x64/EmbeddedBrowserWebView.dll"])
def test_embedded_browser_runtime_exception_does_not_allow_profile_payloads(packager, name):
    assert packager.private_state(Path(name))

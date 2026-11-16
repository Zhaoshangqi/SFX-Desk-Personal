import json
import os
import subprocess
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows packaging helpers")
BUILDER = Path(__file__).resolve().parents[1] / "scripts/build-personal.ps1"


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def helpers(script):
    prelude = (
        "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new(); "
        f"$ast=[Management.Automation.Language.Parser]::ParseFile({quote(BUILDER)},[ref]$null,[ref]$null); "
        "foreach($name in @('Resolve-SfxConfiguredDataRoot','Write-SfxDataLocation')) { "
        "$function=$ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] "
        "-and $node.Name -eq $name},$true) | Select-Object -First 1; "
        "if(-not $function){throw ('Missing profile helper: '+$name)}; "
        ". ([scriptblock]::Create($function.Extent.Text)) }; "
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", prelude + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_builder_supports_optional_data_root_without_running_build():
    source = BUILDER.read_text()
    assert "[string]$DataRoot" in source
    assert "$PSBoundParameters.ContainsKey('DataRoot')" in source
    assert source.index("$configuredDataRoot = Resolve-SfxConfiguredDataRoot") < source.index("-m PyInstaller")
    assert "Write-SfxDataLocation -Destination $destination -DataRoot $configuredDataRoot" in source


def test_sidecar_writer_preserves_profile_and_uses_utf8_without_bom(tmp_path):
    profile = tmp_path / "共享 音效库"
    profile.mkdir()
    database = profile / "app.sqlite3"
    database.write_bytes(b"owned synthetic profile")
    destination = tmp_path / "candidate"
    destination.mkdir()
    assert helpers(
        f"Write-SfxDataLocation -Destination {quote(destination)} -DataRoot {quote(profile)}; "
        "$true | ConvertTo-Json -Compress"
    ) is True
    payload = (destination / "data-location.json").read_bytes()
    assert not payload.startswith(b"\xef\xbb\xbf")
    assert json.loads(payload) == {"version": 1, "dataRoot": str(profile)}
    assert database.read_bytes() == b"owned synthetic profile"
    assert set(profile.iterdir()) == {database}
    assert not (destination / "data").exists()


@pytest.mark.parametrize("root", ["relative", "E:relative", "C:\\profile", "c:\\profile", "\\\\?\\C:\\profile", ""])
def test_sidecar_rejects_invalid_data_root_before_writing(tmp_path, root):
    destination = tmp_path / "candidate"
    destination.mkdir()
    assert helpers(
        "$rejected=$false; try { "
        f"Write-SfxDataLocation -Destination {quote(destination)} -DataRoot {quote(root)} "
        "} catch { $rejected=$true }; $rejected | ConvertTo-Json -Compress"
    ) is True
    assert list(destination.iterdir()) == []


def test_sidecar_rejects_missing_or_directory_database_without_creating_it(tmp_path):
    destination = tmp_path / "candidate"
    destination.mkdir()
    for name in ("missing", "directory-database"):
        profile = tmp_path / name
        if name == "directory-database":
            (profile / "app.sqlite3").mkdir(parents=True)
        assert helpers(
            "$rejected=$false; try { "
            f"Write-SfxDataLocation -Destination {quote(destination)} -DataRoot {quote(profile)} "
            "} catch { $rejected=$_.Exception.Message -like '*app.sqlite3*' }; $rejected | ConvertTo-Json -Compress"
        ) is True
        assert not (destination / "data-location.json").exists()
    assert not (tmp_path / "missing").exists()


def test_sidecar_writer_never_overwrites_existing_binding(tmp_path):
    destination = tmp_path / "candidate"
    destination.mkdir()
    binding = destination / "data-location.json"
    binding.write_bytes(b"preserve existing binding")
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "app.sqlite3").write_bytes(b"owned synthetic")
    assert helpers(
        "$rejected=$false; try { "
        f"Write-SfxDataLocation -Destination {quote(destination)} -DataRoot {quote(profile)} "
        "} catch { $rejected=$true }; $rejected | ConvertTo-Json -Compress"
    ) is True
    assert binding.read_bytes() == b"preserve existing binding"

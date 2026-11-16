import json
import os
import subprocess
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows build path guard")
HELPER = Path(__file__).resolve().parents[1] / "scripts/portable-destination.ps1"


def powershell(script):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); " + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def test_candidate_destination_is_separate_and_new(tmp_path):
    actual = powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; "
        f"Resolve-SfxPortableDestination -Project {quote(tmp_path)} -CandidateName 'reference-qa' | ConvertTo-Json -Compress"
    )
    assert Path(actual) == tmp_path / "portable-candidates/reference-qa/SFX Desk Personal"
    assert not Path(actual).exists()


def test_default_destination_preserves_existing_package_path(tmp_path):
    destination = tmp_path / "portable/SFX Desk Personal"
    destination.mkdir(parents=True)
    actual = powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; "
        f"Resolve-SfxPortableDestination -Project {quote(tmp_path)} | ConvertTo-Json -Compress"
    )
    assert Path(actual) == destination


def test_build_cannot_resolve_destination_on_c_drive():
    assert powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; $rejected=$false; try {{ "
        "Resolve-SfxPortableDestination -Project 'C:\\unexpected' -CandidateName 'qa' | Out-Null } "
        "catch { $rejected=$_.Exception.Message -like '*must stay on E*' }; $rejected | ConvertTo-Json -Compress"
    ) is True


def test_destination_cannot_traverse_file_ancestor(tmp_path):
    (tmp_path / "portable-candidates").write_text("do not overwrite", encoding="utf-8")
    assert powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; $rejected=$false; try {{ "
        f"Resolve-SfxPortableDestination -Project {quote(tmp_path)} -CandidateName 'qa' | Out-Null }} "
        "catch { $rejected=$_.Exception.Message -like '*ordinary directories*' }; $rejected | ConvertTo-Json -Compress"
    ) is True


@pytest.mark.parametrize("candidate", ["..", "../portable", r"..\portable", "C:\\escape", "reference:stream", "bad name", "CON", "nul", "lpt1", ".hidden"])
def test_candidate_names_cannot_escape_or_use_devices(tmp_path, candidate):
    assert powershell(
        f"$ErrorActionPreference='Stop'; $rejected=$false; try {{ . {quote(HELPER)}; "
        f"Resolve-SfxPortableDestination -Project {quote(tmp_path)} -CandidateName {quote(candidate)} | Out-Null }} "
        "catch { $rejected=$_.Exception.Message -like '*Invalid candidate*' }; $rejected | ConvertTo-Json -Compress"
    ) is True


def test_existing_candidate_is_not_overwritten(tmp_path):
    (tmp_path / "portable-candidates/reference-qa").mkdir(parents=True)
    assert powershell(
        f"$ErrorActionPreference='Stop'; $rejected=$false; try {{ . {quote(HELPER)}; "
        f"Resolve-SfxPortableDestination -Project {quote(tmp_path)} -CandidateName 'reference-qa' | Out-Null }} "
        "catch { $rejected=$_.Exception.Message -like '*already exists*' }; $rejected | ConvertTo-Json -Compress"
    ) is True


def test_running_target_is_rejected_but_other_package_allowed(tmp_path):
    destination = tmp_path / "portable/SFX Desk Personal"
    actual = powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; $destination={quote(destination)}; "
        "$processes=@([pscustomobject]@{Path=(Join-Path $destination 'resources/worker/sfx-worker.exe')}); "
        "$rejected=$false; try { Assert-SfxPortableNotRunning -Destination $destination -Processes $processes } catch { $rejected=$true }; "
        "Assert-SfxPortableNotRunning -Destination ($destination + '-other') -Processes $processes; "
        "$rejected | ConvertTo-Json -Compress"
    )
    assert actual is True


def test_unreadable_process_path_fails_closed(tmp_path):
    assert powershell(
        f"$ErrorActionPreference='Stop'; . {quote(HELPER)}; $rejected=$false; try {{ "
        f"Assert-SfxPortableNotRunning -Destination {quote(tmp_path)} -Processes @([pscustomobject]@{{Path=$null}}) }} "
        "catch { $rejected=$true }; $rejected | ConvertTo-Json -Compress"
    ) is True

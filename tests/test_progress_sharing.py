import ctypes
import json
import os
from pathlib import Path
from ctypes import wintypes

import pytest

from sfx_model_kit.index_progress import IndexProgress, read_progress


def test_transient_replace_denial_is_retried(tmp_path, monkeypatch):
    progress = IndexProgress(tmp_path, "job")
    original = Path.replace
    attempts = 0

    def replace(path, target):
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            raise PermissionError("temporary reader denies rename")
        return original(path, target)

    monkeypatch.setattr(Path, "replace", replace)
    progress.stage("models", force=True)
    assert attempts == 3
    assert read_progress(tmp_path, "job")["stage"] == "models"
    assert not progress.snapshot().get("persistenceWarning")


def test_persistent_replace_denial_keeps_last_good_file_and_live_state(tmp_path, monkeypatch):
    progress = IndexProgress(tmp_path, "job")
    before = progress.path.read_bytes()
    original = Path.replace
    attempts = 0

    def replace(path, target):
        nonlocal attempts
        attempts += 1
        raise PermissionError("locked progress receipt")

    monkeypatch.setattr(Path, "replace", replace)
    progress.stage("models", force=True)
    assert progress.path.read_bytes() == before
    snapshot = progress.snapshot()
    assert snapshot["stage"] == "models"
    assert snapshot["persistenceWarning"]
    assert attempts <= 5
    progress.stage("completed", force=True)
    assert attempts <= 5
    assert progress.snapshot()["stage"] == "completed"
    assert not list(tmp_path.rglob("*.partial"))
    snapshot["stage"] = "tampered"
    assert progress.snapshot()["stage"] == "completed"
    monkeypatch.setattr(Path, "replace", original)
    progress.retry_after = 0
    progress.save(force=True)
    assert read_progress(tmp_path, "job")["stage"] == "completed"
    assert not progress.snapshot().get("persistenceWarning")


def test_non_permission_storage_failure_is_not_swallowed(tmp_path, monkeypatch):
    progress = IndexProgress(tmp_path, "job")

    def replace(path, target):
        raise OSError(28, "Disk full")

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(OSError, match="Disk full"):
        progress.stage("models", force=True)


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing semantics")
def test_actual_windows_reader_lock_does_not_abort_progress(tmp_path):
    progress = IndexProgress(tmp_path, "job")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(str(progress.path), 0x80000000, 1, None, 3, 0x80, None)
    assert handle != ctypes.c_void_p(-1).value
    before = json.loads(progress.path.read_text())
    try:
        progress.stage("models", force=True)
        assert progress.snapshot()["stage"] == "models"
        assert progress.snapshot()["persistenceWarning"]
        assert json.loads(progress.path.read_text()) == before
    finally:
        kernel.CloseHandle(handle)
    progress.retry_after = 0
    progress.save(force=True)
    assert read_progress(tmp_path, "job")["stage"] == "models"

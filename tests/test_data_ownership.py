import json
import os
import queue
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest


def initialize_root(root):
    root.mkdir(parents=True)
    initial = Path(__file__).resolve().parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
    with sqlite3.connect(root / "app.sqlite3") as connection:
        connection.executescript(initial.read_text())


def launch_worker(data_root, models, *arguments):
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    return subprocess.Popen(
        [sys.executable, "-u", "-m", "sfx_model_kit.desktop_worker", "--data", str(data_root),
         "--models", str(models), *arguments],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", env=environment,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )


def ready(worker):
    result = queue.Queue()
    threading.Thread(target=lambda: result.put(worker.stdout.readline()), daemon=True).start()
    worker.stdin.write('{"version":1,"id":"ready","method":"health"}\n')
    worker.stdin.flush()
    line = result.get(timeout=40)
    assert line, "worker exited before health response: " + worker.stderr.read()
    return json.loads(line)["result"]


def terminate(worker):
    if worker.poll() is None:
        worker.kill()
    worker.communicate(timeout=20)


def test_duplicate_worker_is_rejected_and_crash_releases_ownership(tmp_path):
    root = tmp_path / "data"
    initialize_root(root)
    first = launch_worker(root, tmp_path / "models")
    second = None
    try:
        assert ready(first)["files"] == 0
        second = launch_worker(root, tmp_path / "models")
        output, error = second.communicate('{"version":1,"id":"duplicate","method":"health"}\n', timeout=40)
        assert second.returncode != 0, "duplicate worker started against a live data root"
        assert not output
        assert "Data root is already in use" in error
        assert ready(first)["files"] == 0
    finally:
        terminate(first)
        if second is not None:
            terminate(second)
    replacement = launch_worker(root, tmp_path / "models")
    try:
        assert ready(replacement)["files"] == 0
    finally:
        terminate(replacement)


def test_workers_with_different_roots_can_run_together(tmp_path):
    initialize_root(tmp_path / "first")
    initialize_root(tmp_path / "second")
    first = launch_worker(tmp_path / "first", tmp_path / "models")
    second = launch_worker(tmp_path / "second", tmp_path / "models")
    try:
        assert ready(first)["dataRoot"] != ready(second)["dataRoot"]
    finally:
        terminate(first)
        terminate(second)


def test_hosted_worker_requires_live_session_and_actual_parent(tmp_path):
    from sfx_model_kit.data_ownership import DESKTOP_LEASE, open_lease
    root = tmp_path / "data"
    initialize_root(root)
    lease_path = root / DESKTOP_LEASE
    with open_lease(lease_path) as desktop:
        desktop.write(json.dumps({"version": 1, "session": "test-session", "pid": os.getpid()}).encode())
        child = launch_worker(root, tmp_path / "models", "--desktop-session", "test-session")
        try:
            assert ready(child)["files"] == 0
            duplicate = launch_worker(root, tmp_path / "models", "--desktop-session", "test-session")
            try:
                output, error = duplicate.communicate("", timeout=40)
                assert duplicate.returncode != 0 and not output
                assert "Data root is already in use" in error
            finally:
                terminate(duplicate)
        finally:
            terminate(child)
        for payload, token in [
            ({"version": 1, "session": "test-session", "pid": os.getpid()}, "wrong-session"),
            ({"version": 1, "session": "test-session", "pid": os.getpid() + 1}, "test-session"),
        ]:
            desktop.seek(0)
            desktop.truncate()
            desktop.write(json.dumps(payload).encode())
            rejected = launch_worker(root, tmp_path / "models", "--desktop-session", token)
            try:
                output, error = rejected.communicate("", timeout=40)
                assert rejected.returncode != 0 and not output
                assert "does not belong" in error
            finally:
                terminate(rejected)
    stale = launch_worker(root, tmp_path / "models", "--desktop-session", "test-session")
    try:
        output, error = stale.communicate("", timeout=40)
        assert stale.returncode != 0 and not output
        assert "not active" in error
    finally:
        terminate(stale)


def test_active_leases_cannot_be_replaced_and_stale_files_do_not_block(tmp_path):
    from sfx_model_kit.data_ownership import DESKTOP_LEASE, WORKER_LEASE, DataRootInUse, WorkerOwnership
    root = tmp_path / "data"
    root.mkdir()
    for name in [DESKTOP_LEASE, WORKER_LEASE]:
        (root / name).write_text("stale owner data")
    owner = WorkerOwnership(root)
    try:
        for name in [DESKTOP_LEASE, WORKER_LEASE]:
            with pytest.raises(OSError):
                (root / name).unlink()
            with pytest.raises(OSError):
                (root / name).write_text("replace active owner")
        with pytest.raises(DataRootInUse):
            WorkerOwnership(Path(str(root).upper()) / ".")
    finally:
        owner.close()
    replacement = WorkerOwnership(root)
    replacement.close()


def test_competing_worker_cannot_recover_active_render(tmp_path):
    root = tmp_path / "data"
    initialize_root(root)
    first = launch_worker(root, tmp_path / "models")
    second = None
    try:
        ready(first)
        with sqlite3.connect(root / "app.sqlite3") as connection:
            connection.execute("INSERT INTO render_jobs VALUES('active','project','running','{}',NULL,NULL,'now','now')")
        before = (root / "app.sqlite3").stat().st_mtime_ns
        second = launch_worker(root, tmp_path / "models")
        output, error = second.communicate("", timeout=40)
        assert second.returncode != 0 and not output
        assert "Data root is already in use" in error
        assert (root / "app.sqlite3").stat().st_mtime_ns == before
        with sqlite3.connect(root / "app.sqlite3") as connection:
            assert connection.execute("SELECT state FROM render_jobs WHERE id='active'").fetchone()[0] == "running"
    finally:
        terminate(first)
        if second is not None:
            terminate(second)


def test_service_initialization_failure_does_not_leave_a_live_lease(tmp_path):
    from sfx_model_kit.data_ownership import WorkerOwnership
    (tmp_path / "data").mkdir()
    with sqlite3.connect(tmp_path / "data/app.sqlite3"):
        pass
    broken = launch_worker(tmp_path / "data", tmp_path / "models")
    try:
        output, error = broken.communicate("", timeout=40)
        assert broken.returncode != 0 and not output
        assert "native initialization required" in error
    finally:
        terminate(broken)
    owner = WorkerOwnership(tmp_path / "data")
    owner.close()


def test_new_desktop_lease_invalidates_stale_session_before_publication(tmp_path):
    from sfx_model_kit.data_ownership import DESKTOP_LEASE, DataRootInUse, WorkerOwnership, open_lease
    root = tmp_path / "data"
    root.mkdir()
    marker = root / DESKTOP_LEASE
    marker.write_text(json.dumps({"version": 1, "session": "dead-session", "pid": os.getppid()}))
    with open_lease(marker, reset=True):
        assert marker.read_bytes() == b""
        with pytest.raises(DataRootInUse, match="metadata is invalid"):
            WorkerOwnership(root, "dead-session")
    fresh = WorkerOwnership(root)
    fresh.close()


def test_ancestor_validation_rejects_self_and_invalid_pids():
    from sfx_model_kit.data_ownership import has_live_ancestor
    assert has_live_ancestor(os.getppid())
    for invalid in (os.getpid(), 0, -1, True, "123", 0xFFFFFFFF):
        assert not has_live_ancestor(invalid)


def test_recycled_parent_identity_cannot_authorize_a_worker(monkeypatch):
    from sfx_model_kit import data_ownership

    @contextmanager
    def recycled_parent(chain):
        assert chain == [os.getpid(), os.getppid()]
        yield [100, 200]

    monkeypatch.setattr(data_ownership, "live_processes", recycled_parent, raising=False)
    assert not data_ownership.has_live_ancestor(os.getppid())


def test_inaccessible_parent_identity_fails_closed(monkeypatch):
    from sfx_model_kit import data_ownership

    @contextmanager
    def inaccessible(chain):
        raise PermissionError("process identity unavailable")
        yield

    monkeypatch.setattr(data_ownership, "live_processes", inaccessible, raising=False)
    assert not data_ownership.has_live_ancestor(os.getppid())

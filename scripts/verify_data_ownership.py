import ctypes
import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path

import psutil
from PIL import ImageGrab
from playwright.sync_api import sync_playwright

from verify_worker_lifecycle import sha256


def windows_for(process_id):
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    windows = []

    def title(handle):
        buffer = ctypes.create_unicode_buffer(4096)
        user.GetWindowTextW(handle, buffer, len(buffer))
        return buffer.value

    def visit(handle, unused):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == process_id:
            contents = []

            def child(child_handle, child_unused):
                contents.append(title(child_handle))
                return True

            user.EnumChildWindows(handle, callback_type(child), 0)
            windows.append((handle, title(handle), contents))
        return True

    user.EnumWindows(callback_type(visit), 0)
    return windows


def dismiss_owned_dialog(process, screenshot):
    deadline = time.monotonic() + 35
    last_contents = []
    while time.monotonic() < deadline:
        assert process.poll() is None, "duplicate desktop exited without showing its explanation"
        for handle, title, contents in windows_for(process.pid):
            if "数据目录保护" in title:
                script = (
                    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                    "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
                    f"$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{handle}); "
                    "$root.FindAll([System.Windows.Automation.TreeScope]::Subtree, "
                    "[System.Windows.Automation.Condition]::TrueCondition) | "
                    "ForEach-Object { $_.Current.Name } | ConvertTo-Json -Compress"
                )
                labels = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script],
                    capture_output=True, text=True, encoding="utf-8", timeout=20,
                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
                contents = json.loads(labels.stdout)
                if isinstance(contents, str):
                    contents = [contents]
                last_contents = contents
                if "占用" not in " ".join(contents):
                    ImageGrab.grab(window=handle).save(screenshot)
                    continue
                ImageGrab.grab(window=handle).save(screenshot)
                user = ctypes.WinDLL("user32", use_last_error=True)
                user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                assert user.PostMessageW(handle, 0x0010, 0, 0)
                assert process.wait(timeout=20) == 0
                return {"pid": process.pid, "title": title, "message": contents, "exitCode": process.returncode}
        time.sleep(.2)
    raise AssertionError(f"No complete data ownership dialog was observed: {last_contents}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    specification = importlib.util.spec_from_file_location("ownership_under_test", project / "src/sfx_model_kit/data_ownership.py")
    ownership = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(ownership)
    portable = project / "portable/SFX Desk Personal"
    executable = portable / "SFX Desk Personal.exe"
    worker_executable = portable / "resources/worker/sfx-worker.exe"
    qa = project / ".cache" / ("ownership-ui-" + uuid.uuid4().hex)
    qa.mkdir()
    report = {"qaRoot": str(qa), "applicationSha256": sha256(executable),
              "workerSha256": sha256(worker_executable), "passed": False}
    roots = []
    owned = []
    browsers = []
    environment = dict(os.environ, TEMP=str(qa), TMP=str(qa))
    environment.pop("PYTHONPATH", None)
    def launch(data_root, visible=False):
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 1 if visible else 0
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = subprocess.Popen([str(executable)], cwd=portable, startupinfo=startup,
            env=dict(environment, SFX_DESK_DATA_ROOT=str(data_root),
                     WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}"))
        root = psutil.Process(process.pid)
        assert Path(root.exe()).resolve() == executable.resolve()
        roots.append((process, root))
        owned.append(root)
        return process, root, port

    def attach(playwright, process, port):
        deadline = time.monotonic() + 45
        last_error = None
        while time.monotonic() < deadline:
            assert process.poll() is None
            try:
                browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=1500)
                browsers.append(browser)
                context = browser.contexts[0]
                page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=45000)
                page.wait_for_url("**tauri**", timeout=45000)
                page.get_by_role("searchbox").wait_for(timeout=45000)
                return page
            except Exception as error:
                last_error = error
                time.sleep(.3)
        raise AssertionError(f"Desktop page did not become ready: {last_error}")

    def request(page):
        return page.evaluate("() => window.__TAURI_INTERNALS__.invoke('worker_request', {method:'health', params:{}})")

    try:
        with sync_playwright() as playwright:
            data = qa / "data"
            app, root, port = launch(data)
            page = attach(playwright, app, port)
            report["firstHealth"] = request(page)
            first_session = json.loads((data / ".desktop-owner.lock").read_text())["session"]
            with sqlite3.connect(data / "app.sqlite3") as connection:
                connection.execute("INSERT INTO render_jobs VALUES('sentinel','project','running','{}',NULL,NULL,'now','now')")
            duplicate, duplicate_root, unused_port = launch(Path(str(data).upper()) / ".", visible=True)
            report["duplicateDesktop"] = dismiss_owned_dialog(duplicate, qa / "duplicate-dialog.png")
            assert not duplicate_root.is_running()
            with sqlite3.connect(data / "app.sqlite3") as connection:
                assert connection.execute("SELECT state FROM render_jobs WHERE id='sentinel'").fetchone()[0] == "running"
            rejected = subprocess.run([str(worker_executable), "--data", str(data), "--models", str(portable / "resources/models")],
                input="", capture_output=True, text=True, encoding="utf-8", env=environment,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=40)
            assert rejected.returncode != 0 and not rejected.stdout
            assert "Data root is already in use" in rejected.stderr
            report["duplicateWorkerRejected"] = True
            assert request(page)["files"] == 0

            other_app, other_root, other_port = launch(qa / "other")
            other_page = attach(playwright, other_app, other_port)
            report["separateRootHealth"] = request(other_page)
            assert report["firstHealth"]["dataRoot"] != report["separateRootHealth"]["dataRoot"]
            assert app.poll() is None and other_app.poll() is None

            descendants = root.children(recursive=True)
            owned.extend(descendants)
            workers = [child for child in descendants if child.name().lower() == "sfx-worker.exe"]
            assert len(workers) == 1
            app.kill()
            app.wait(timeout=20)
            workers[0].wait(timeout=20)
            report["hostCrashWorkerExited"] = not workers[0].is_running()
            assert report["hostCrashWorkerExited"]
            restart, restart_root, restart_port = launch(data)
            restart_page = attach(playwright, restart, restart_port)
            report["restartHealth"] = request(restart_page)
            assert json.loads((data / ".desktop-owner.lock").read_text())["session"] != first_session
            with sqlite3.connect(data / "app.sqlite3") as connection:
                state = connection.execute("SELECT state FROM render_jobs WHERE id='sentinel'").fetchone()[0]
                assert state == "interrupted"
            report["recoveryOnlyAfterOwnerExit"] = state

            leftover_root = qa / "leftover"
            leftover_root.mkdir()
            with ownership.open_lease(leftover_root / ownership.WORKER_LEASE):
                leftover, leftover_process, unused_port = launch(leftover_root, visible=True)
                report["survivingWorkerBlocksDesktop"] = dismiss_owned_dialog(leftover, qa / "leftover-dialog.png")
                assert not (leftover_root / "app.sqlite3").exists()
                assert not (leftover_root / "cache").exists()
            fresh, fresh_root, fresh_port = launch(leftover_root)
            report["releasedWorkerLeaseHealth"] = request(attach(playwright, fresh, fresh_port))
            report["alerts"] = restart_page.get_by_role("alert").all_text_contents()
            assert not report["alerts"]
            report["passed"] = True
    finally:
        for process, root in roots:
            try:
                owned.extend(root.children(recursive=True))
                if root.is_running():
                    root.kill()
                process.wait(timeout=15)
            except psutil.NoSuchProcess:
                pass
        for process in reversed(owned):
            try:
                if process.is_running():
                    process.kill()
                process.wait(timeout=10)
            except psutil.NoSuchProcess:
                pass
        report["remainingOwnedPids"] = sorted({process.pid for process in owned if process.is_running()})
        report["passed"] = report["passed"] and not report["remainingOwnedPids"]
        (project / "reports/data-ownership-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert report["passed"], report


if __name__ == "__main__":
    main()

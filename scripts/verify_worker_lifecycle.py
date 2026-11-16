import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf
from playwright.sync_api import sync_playwright


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    qa = project / ".cache" / ("worker-lifecycle-" + str(uuid.uuid4()))
    audio_root = qa / "audio"
    audio_root.mkdir(parents=True)
    source = audio_root / "lifecycle-tone.wav"
    sf.write(source, np.sin(np.arange(480000) * 2 * np.pi * 440 / 48000) * .1, 48000)
    before = sha256(source)
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(qa / "data"),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9226", TEMP=str(qa), TMP=str(qa))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    executable = portable / "SFX Desk Personal.exe"
    app = subprocess.Popen([str(executable)], cwd=portable, env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    assert Path(root.exe()).resolve() == executable.resolve()
    owned = [root]
    report = {"qaRoot": str(qa), "appPid": app.pid, "appSha256": sha256(executable),
              "workerSha256": sha256(portable / "resources/worker/sfx-worker.exe"), "passed": False}
    browser = None
    try:
        with sync_playwright() as playwright:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                assert app.poll() is None, "Test desktop exited before CDP became available"
                try:
                    browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:9226", timeout=1500)
                    break
                except Exception:
                    time.sleep(.3)
            assert browser is not None, "Test desktop debugging endpoint unavailable"
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=45000)
            page.wait_for_url("**tauri**", timeout=45000)
            page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function'")

            def request(method, params=None):
                return page.evaluate("async ({method, params}) => window.__TAURI_INTERNALS__.invoke('worker_request', {method, params})", {"method": method, "params": params or {}})

            scan = request("start_scan", {"root": str(audio_root)})
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                status = next(item for item in request("jobs") if item["id"] == scan["jobId"])
                if status["state"] in ("completed", "failed"):
                    break
                time.sleep(.3)
            assert status["state"] == "completed" and status["completed"] == 1, status
            file_id = request("search", {"query": "lifecycle-tone", "mode": "keyword"})["results"][0]["id"]
            saved = request("save_project", {"project": {"name": "Worker crash fixture", "layers": [
                {"fileId": file_id, "loops": 32, "speed": .25, "effects": [{"type": "distortion"}, {"type": "reverb"}]}]}})

            def await_render_process():
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    descendants = root.children(recursive=True)
                    owned.extend(descendants)
                    workers = [process for process in descendants if process.name().lower() == "sfx-worker.exe"]
                    for worker in workers:
                        encoders = [process for process in worker.children(recursive=True) if process.name().lower() == "ffmpeg.exe"]
                        if encoders:
                            return worker, encoders[0]
                    time.sleep(.02)
                raise AssertionError("No live render subprocess observed; crash test cannot be claimed")

            first = request("render_project", {"project_id": saved["id"], "expected_revision": saved["revision"]})
            worker, encoder = await_render_process()
            worker.kill()
            worker.wait(timeout=10)
            encoder.wait(timeout=10)
            report["workerCrash"] = {"workerPid": worker.pid, "encoderPid": encoder.pid, "encoderExited": not encoder.is_running()}
            assert report["workerCrash"]["encoderExited"]
            deadline = time.monotonic() + 20
            recovered = None
            while time.monotonic() < deadline:
                try:
                    recovered = next(item for item in request("render_history") if item["id"] == first["jobId"])
                    break
                except Exception:
                    time.sleep(.4)
            assert recovered and recovered["state"] == "interrupted", recovered
            report["recoveredJob"] = recovered["state"]
            request("render_project", {"project_id": saved["id"], "expected_revision": saved["revision"]})
            worker, encoder = await_render_process()
            owned.extend(root.children(recursive=True))
            app.kill()
            app.wait(timeout=10)
            worker.wait(timeout=10)
            encoder.wait(timeout=10)
            report["appCrash"] = {"workerPid": worker.pid, "encoderPid": encoder.pid,
                                  "workerExited": not worker.is_running(), "encoderExited": not encoder.is_running()}
            assert report["appCrash"]["workerExited"] and report["appCrash"]["encoderExited"]
            report["sourceUnchanged"] = before == sha256(source)
            assert report["sourceUnchanged"]
            report["passed"] = True
    finally:
        try:
            owned.extend(root.children(recursive=True))
        except psutil.NoSuchProcess:
            pass
        for process in reversed(owned):
            try:
                if process.is_running():
                    process.kill()
                process.wait(timeout=5)
            except psutil.NoSuchProcess:
                pass
        app.wait(timeout=10)
        report["remainingOwnedPids"] = sorted({process.pid for process in owned if process.is_running()})
        (project / "reports/worker-lifecycle-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert not report["remainingOwnedPids"], report


if __name__ == "__main__":
    main()

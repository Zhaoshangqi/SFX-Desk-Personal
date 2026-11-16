import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf
from playwright.sync_api import sync_playwright

from verify_worker_lifecycle import sha256


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    qa = project / ".cache" / ("backup-ui-" + uuid.uuid4().hex)
    audio_root = qa / "audio"
    audio_root.mkdir(parents=True)
    source = audio_root / "backup-tone.wav"
    sf.write(source, np.sin(np.arange(48000) * 2 * np.pi * 440 / 48000) * .1, 48000)
    before = sha256(source)
    port = 19328
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(qa / "data"),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}", TEMP=str(qa), TMP=str(qa))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    executable = portable / "SFX Desk Personal.exe"
    app = subprocess.Popen([str(executable)], cwd=portable, env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    assert Path(root.exe()).resolve() == executable.resolve()
    owned = [root]
    report = {"qaRoot": str(qa), "appPid": app.pid, "applicationSha256": sha256(executable),
        "workerSha256": sha256(portable / "resources/worker/sfx-worker.exe"), "passed": False}
    try:
        with sync_playwright() as playwright:
            browser = None
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                assert app.poll() is None
                try:
                    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=1500)
                    break
                except Exception:
                    time.sleep(.3)
            assert browser is not None
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=45000)
            page.set_default_timeout(90000)
            page.wait_for_url("**tauri**")
            page.get_by_role("searchbox").wait_for()

            def request(method, params=None):
                return page.evaluate("async ({method, params}) => window.__TAURI_INTERNALS__.invoke('worker_request', {method, params}).catch(error => { throw new Error(typeof error === 'object' && error && 'message' in error ? String(error.message) : String(error)); })", {"method": method, "params": params or {}})

            scan = request("start_scan", {"root": str(audio_root)})
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                status = next(item for item in request("jobs") if item["id"] == scan["jobId"])
                if status["state"] in ("completed", "failed"):
                    break
                page.wait_for_timeout(300)
            assert status["state"] == "completed" and status["completed"] == 1, status
            record = request("search", {"query": "backup-tone", "mode": "keyword"})["results"][0]
            empty_backup = request("export_personal_backup", {"destination": str(qa / "empty-backup")})
            request("batch_annotate", {"file_ids": [record["id"]], "add_tags": ["备份验收"], "favorite": True, "note": "备份中的原备注"})
            folder = request("save_collection", {"name": "备份项目", "kind": "folder"})
            playlist = request("save_collection", {"name": "参考音效", "kind": "playlist", "parent_id": folder["id"]})
            request("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], "add_ids": [record["id"]]})
            request("save_search", {"name": "已选素材", "options": {"query": "backup-tone", "mode": "keyword", "filters": {"playlistId": playlist["id"]}}})
            saved_project = request("save_project", {"project": {"name": "备份分层", "layers": [{"fileId": record["id"], "offset": .25}]}})
            page.get_by_role("button", name="素材管理", exact=True).click()
            panel = page.locator(".backup-panel")
            panel.get_by_text("个人记录备份与恢复", exact=True).click()
            panel.get_by_label("备份目录", exact=True).fill(str(qa / "exports"))
            panel.get_by_role("button", name="导出个人备份", exact=True).click()
            panel.get_by_text("备份已写入并校验", exact=False).wait_for()
            backups = list((qa / "exports").glob("*.sfxbackup"))
            assert len(backups) == 1
            request("batch_annotate", {"file_ids": [record["id"]], "remove_tags": ["备份验收"], "add_tags": ["当前新增标签"], "note": "恢复前的新备注"})
            panel.get_by_label("恢复文件路径", exact=True).fill(str(backups[0]))
            panel.get_by_label("恢复方式", exact=True).select_option("replace")
            panel.get_by_role("button", name="预览恢复", exact=True).click()
            panel.get_by_role("heading", name="恢复预览 · 素材引用已匹配", exact=True).wait_for()
            assert panel.get_by_role("button", name="确认执行恢复", exact=True).is_disabled()
            assert request("detail", {"file_id": record["id"]})["favoriteNote"] == "恢复前的新备注"
            report["previewText"] = panel.locator(".backup-preview").inner_text()
            report["layout"] = page.evaluate("({width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth, scrollHeight: document.documentElement.scrollHeight})")
            page.screenshot(path=str(project / "reports/backup-workspace-2026-09-07.png"))
            assert report["layout"]["scrollWidth"] <= report["layout"]["width"]
            panel.get_by_label("我已检查恢复方式、冲突与素材匹配", exact=True).check()
            panel.get_by_role("button", name="确认执行恢复", exact=True).click()
            panel.get_by_text("恢复已完成", exact=False).wait_for()
            recovered = request("detail", {"file_id": record["id"]})
            assert recovered["favoriteNote"] == "备份中的原备注" and recovered["tags"] == ["备份验收"]
            assert request("playlist_items", {"collection_id": playlist["id"]})["total"] == 1
            restored_project = request("load_project", {"project_id": saved_project["id"]})
            assert restored_project["project"]["layers"][0]["offset"] == .25
            assert restored_project["revision"] > saved_project["revision"]
            recovery_files = list((qa / "data/backups").glob("*.sfxbackup"))
            assert len(recovery_files) == 1
            report["backup"] = str(backups[0])
            report["recoveryBackup"] = str(recovery_files[0])
            page.reload()
            page.get_by_role("button", name="素材管理", exact=True).click()
            page.get_by_role("button", name="打开 参考音效", exact=True).click()
            page.get_by_role("button", name="选择 backup-tone.wav", exact=True).click()
            page.wait_for_function("document.querySelector('.organization-workspace textarea[aria-label=\"收藏备注\"]')?.value === '备份中的原备注'")
            report["reloadRestored"] = True
            panel.get_by_text("个人记录备份与恢复", exact=True).click()
            panel.get_by_label("恢复文件路径", exact=True).fill(str(recovery_files[0]))
            panel.get_by_label("恢复方式", exact=True).select_option("replace")
            panel.get_by_role("button", name="预览恢复", exact=True).click()
            panel.get_by_role("heading", name="恢复预览 · 素材引用已匹配", exact=True).wait_for()
            panel.get_by_label("我已检查恢复方式、冲突与素材匹配", exact=True).check()
            panel.get_by_role("button", name="确认执行恢复", exact=True).click()
            panel.get_by_text("恢复已完成", exact=False).wait_for()
            assert request("detail", {"file_id": record["id"]})["favoriteNote"] == "恢复前的新备注"
            report["recoveryRoundtrip"] = True
            stale_project = request("load_project", {"project_id": saved_project["id"]})
            stale_collection = next(item for item in request("organization")["collections"] if item["id"] == playlist["id"])

            def restore_through_ui(backup_path):
                panel.get_by_label("恢复文件路径", exact=True).fill(str(backup_path))
                panel.get_by_role("button", name="预览恢复", exact=True).click()
                panel.get_by_role("heading", name="恢复预览 · 素材引用已匹配", exact=True).wait_for()
                panel.get_by_label("我已检查恢复方式、冲突与素材匹配", exact=True).check()
                panel.get_by_role("button", name="确认执行恢复", exact=True).click()
                panel.get_by_text("恢复已完成", exact=False).wait_for()

            restore_through_ui(empty_backup["path"])
            assert not request("organization")["collections"]
            worker = next(process for process in root.children(recursive=True) if process.name().lower() == "sfx-worker.exe")
            owned.append(worker)
            worker.kill()
            worker.wait(timeout=10)
            deadline = time.monotonic() + 30
            restarted = False
            while time.monotonic() < deadline:
                try:
                    request("health")
                    restarted = True
                    break
                except Exception:
                    page.wait_for_timeout(300)
            assert restarted
            restore_through_ui(backups[0])
            fresh_project = request("load_project", {"project_id": saved_project["id"]})
            fresh_collection = next(item for item in request("organization")["collections"] if item["id"] == playlist["id"])
            assert fresh_project["revision"] > stale_project["revision"]
            assert fresh_collection["revision"] > stale_collection["revision"]
            for method, params in (
                ("save_project", {"project_id": saved_project["id"], "expected_revision": stale_project["revision"], "project": stale_project["project"]}),
                ("save_collection", {"collection_id": playlist["id"], "expected_revision": stale_collection["revision"], "name": "不能写入的旧编辑", "kind": "playlist"}),
            ):
                try:
                    request(method, params)
                except Exception as error:
                    assert "更新" in str(error), str(error)
                else:
                    raise AssertionError("A stale editor was allowed to overwrite restored records")
            report["revisionFenceSurvivedWorkerRestart"] = {"oldProject": stale_project["revision"], "newProject": fresh_project["revision"], "oldCollection": stale_collection["revision"], "newCollection": fresh_collection["revision"]}
            report["sourceUnchanged"] = sha256(source) == before
            report["alerts"] = page.get_by_role("alert").all_text_contents()
            report["health"] = request("health")
            report["passed"] = report["sourceUnchanged"] and not report["alerts"]
            owned.extend(root.children(recursive=True))
            browser.close()
    finally:
        if app.poll() is None:
            owned.extend(root.children(recursive=True))
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"(Get-Process -Id {app.pid}).CloseMainWindow()"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                root.kill()
                app.wait(timeout=10)
        _, alive = psutil.wait_procs(owned, timeout=10)
        report["remainingOwnedPids"] = [process.pid for process in alive if process.is_running()]
        report["passed"] = report["passed"] and not report["remainingOwnedPids"]
        (project / "reports/backup-ui-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert report["passed"], report


if __name__ == "__main__":
    main()

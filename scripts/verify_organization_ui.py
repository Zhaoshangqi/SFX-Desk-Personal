import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psutil
from playwright.sync_api import sync_playwright


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    token = uuid.uuid4().hex[:10]
    qa = project / ".cache" / ("organization-ui-" + token)
    qa.mkdir()
    port = 19327
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(portable / "data"),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}", TEMP=str(qa), TMP=str(qa))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    executable = portable / "SFX Desk Personal.exe"
    app = subprocess.Popen([str(executable)], cwd=portable, env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    assert Path(root.exe()).resolve() == executable.resolve()
    owned = [root]
    report = {"appPid": app.pid, "applicationSha256": sha256(executable),
        "workerSha256": sha256(portable / "resources/worker/sfx-worker.exe"), "passed": False}
    tag, folder_name, playlist_name, saved_name = (prefix + token for prefix in ("验收标签-", "验收项目-", "验收候选-", "验收搜索-"))
    original = []
    created = []
    browser = None
    try:
        with sync_playwright() as playwright:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                assert app.poll() is None, "Test app exited before its debug endpoint became available"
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
            page.get_by_role("searchbox", name="搜索音效").wait_for()

            def request(method, params=None):
                return page.evaluate("async ({method, params}) => window.__TAURI_INTERNALS__.invoke('worker_request', {method, params})", {"method": method, "params": params or {}})

            def await_value(callback, predicate):
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    value = callback()
                    if predicate(value):
                        return value
                    page.wait_for_timeout(100)
                raise AssertionError(f"Expected persisted state not observed: {value}")

            report["health"] = request("health")
            assert report["health"]["files"] == 157738, report["health"]
            candidates = request("search", {"query": "metal door", "mode": "keyword", "limit": 200})["results"]
            selected = []
            for candidate in candidates:
                if (sum(item["fileName"] == candidate["fileName"] for item in candidates) == 1
                        and candidate["sizeBytes"] < 50000000 and Path(candidate["path"]).is_file()):
                    selected.append(candidate)
                    if len(selected) == 2:
                        break
            assert len(selected) == 2, "Two uniquely selectable online real library files are required"
            original = [request("detail", {"file_id": item["id"]}) for item in selected]
            before = {item["path"]: sha256(Path(item["path"])) for item in original}
            search_panel = page.locator("main.workspace")
            organization = page.locator("main.organization-workspace")
            try:
                page.get_by_role("button", name="素材管理", exact=True).click()
                organization.get_by_role("button", name="新建文件夹", exact=True).click()
                organization.get_by_label("集合名称", exact=True).fill(folder_name)
                organization.get_by_role("button", name="创建", exact=True).click()
                organization.get_by_role("button", name="打开 " + folder_name, exact=True).wait_for()
                folder = next(item for item in request("organization")["collections"] if item["name"] == folder_name)
                created.append(folder["id"])
                organization.get_by_role("button", name="新建播放列表", exact=True).click()
                organization.get_by_label("集合名称", exact=True).fill(playlist_name)
                organization.get_by_label("集合描述", exact=True).fill("真实音效库界面验收；只保存引用")
                organization.get_by_role("button", name="创建", exact=True).click()
                organization.get_by_role("button", name="打开 " + playlist_name, exact=True).wait_for()
                playlist = next(item for item in request("organization")["collections"] if item["name"] == playlist_name)
                created.append(playlist["id"])
                assert playlist["parent_id"] == folder["id"], playlist
                page.get_by_role("button", name="搜索工作台", exact=False).click()
                search_panel.get_by_role("button", name="关键词", exact=True).click()
                search_panel.get_by_role("searchbox").fill("metal door")
                search_panel.get_by_role("button", name="搜索", exact=True).click()
                search_panel.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
                for item in selected:
                    search_panel.get_by_role("checkbox", name="勾选 " + item["fileName"], exact=True).check()
                search_panel.get_by_role("button", name="选择 " + selected[0]["fileName"], exact=True).click()
                search_panel.get_by_label("加入的播放列表", exact=True).select_option(playlist["id"])
                search_panel.get_by_role("button", name="加入列表", exact=True).click()
                await_value(lambda: request("playlist_items", {"collection_id": playlist["id"]}), lambda value: value["total"] == 2)
                search_panel.get_by_label("批量标签", exact=True).fill(tag)
                search_panel.get_by_role("button", name="添加标签", exact=True).click()
                await_value(lambda: request("detail", {"file_id": selected[1]["id"]}), lambda value: tag in value["tags"])
                search_panel.get_by_label("收藏备注", exact=True).fill("已试听的金属门候选")
                search_panel.get_by_role("button", name="收藏并保存备注", exact=True).click()
                await_value(lambda: request("detail", {"file_id": selected[1]["id"]}), lambda value: value["favoriteNote"] == "已试听的金属门候选")
                search_panel.get_by_text("标签、列表与更多筛选 / 保存搜索", exact=True).click()
                search_panel.get_by_label("标签筛选", exact=True).select_option(tag)
                search_panel.get_by_role("button", name="搜索", exact=True).click()
                search_panel.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
                assert search_panel.get_by_role("checkbox", name="勾选 ").count() == 2
                search_panel.get_by_label("保存搜索名称", exact=True).fill(saved_name)
                search_panel.get_by_role("button", name="保存本次搜索", exact=True).click()
                await_value(lambda: request("organization"), lambda value: any(item["name"] == saved_name for item in value["savedSearches"]))
                page.get_by_role("button", name="素材管理", exact=True).click()
                organization.get_by_role("button", name="打开 " + playlist_name, exact=True).click()
                organization.get_by_role("button", name="上移 " + selected[1]["fileName"], exact=True).click()
                ordered = await_value(lambda: request("playlist_items", {"collection_id": playlist["id"]}), lambda value: value["items"][0]["id"] == selected[1]["id"])
                organization.get_by_role("button", name="选择 " + selected[1]["fileName"], exact=True).click()
                audio = page.get_by_label("音频预览", exact=True)
                audio.wait_for()
                audio.evaluate("audio => audio.play()")
                page.wait_for_function("document.querySelector('audio[aria-label=\"音频预览\"]')?.currentTime > .15")
                report["audio"] = audio.evaluate("audio => ({duration: audio.duration, currentTime: audio.currentTime, readyState: audio.readyState})")
                audio.evaluate("audio => audio.pause()")
                await_value(lambda: request("organization"), lambda value: any(item["fileId"] == selected[1]["id"] and item["action"] == "play" for item in value["recent"]))
                report["playlist"] = {"id": playlist["id"], "parentId": playlist["parent_id"], "orderedFileIds": [item["id"] for item in ordered["items"]]}
                report["layout"] = page.evaluate("({width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth, scrollHeight: document.documentElement.scrollHeight})")
                page.screenshot(path=str(project / "reports/organization-workspace-2026-09-07.png"))
                assert report["layout"]["scrollWidth"] <= report["layout"]["width"]
                page.reload()
                page.get_by_role("button", name="素材管理", exact=True).click()
                organization.get_by_role("button", name="打开 " + playlist_name, exact=True).click()
                organization.get_by_role("button", name="选择 " + selected[1]["fileName"], exact=True).click()
                page.wait_for_function("document.querySelector('.organization-workspace textarea[aria-label=\"收藏备注\"]')?.value === '已试听的金属门候选'")
                assert tag in organization.locator(".metadata-editor .tag-chips").inner_text()
                organization.get_by_text("保存的搜索", exact=True).click()
                organization.get_by_role("button", name=re.compile("^" + re.escape(saved_name))).click()
                search_panel.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
                assert search_panel.get_by_role("searchbox").input_value() == "metal door"
                assert search_panel.get_by_label("标签筛选", exact=True).input_value() == tag
                assert search_panel.get_by_role("checkbox", name="勾选 ").count() == 2
                report["reloadRestored"] = True
                report["sourceUnchanged"] = before == {item["path"]: sha256(Path(item["path"])) for item in original}
                report["alerts"] = page.get_by_role("alert").all_text_contents()
                assert report["sourceUnchanged"] and not report["alerts"], report
                report["passed"] = True
            finally:
                for item in original:
                    request("batch_annotate", {"file_ids": [item["id"]], "remove_tags": [tag], "favorite": item["favorite"], "note": item.get("favoriteNote", "") if item["favorite"] else None})
                request("delete_search", {"name": saved_name})
                for collection_id in reversed(created):
                    current = next((item for item in request("organization")["collections"] if item["id"] == collection_id), None)
                    if current:
                        request("delete_collection", {"collection_id": collection_id, "expected_revision": current["revision"]})
                report["temporaryRecordsRemoved"] = not any(item["id"] in created for item in request("organization")["collections"])
                for item in original:
                    restored = request("detail", {"file_id": item["id"]})
                    assert restored["tags"] == item["tags"] and restored["favorite"] == item["favorite"] and restored["favoriteNote"] == item["favoriteNote"]
                report["originalAnnotationsRestored"] = True
                owned.extend(root.children(recursive=True))
            browser.close()
    finally:
        if app.poll() is None:
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"(Get-Process -Id {app.pid}).CloseMainWindow()"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                root.kill()
                app.wait(timeout=10)
        _, alive = psutil.wait_procs(owned, timeout=10)
        report["remainingOwnedPids"] = [process.pid for process in alive if process.is_running()]
        report["passed"] = report["passed"] and not report["remainingOwnedPids"]
        (project / "reports/organization-ui-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert report["passed"], report


if __name__ == "__main__":
    main()

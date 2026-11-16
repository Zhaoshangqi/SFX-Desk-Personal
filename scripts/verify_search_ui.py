import argparse
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psutil
from playwright.sync_api import expect, sync_playwright

from verify_organization_ui import sha256


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-date", default="2026-09-07")
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.report_date):
        parser.error("report-date must be YYYY-MM-DD")
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    qa = project / ".cache" / ("search-ui-" + uuid.uuid4().hex)
    data = qa / "data"
    data.mkdir(parents=True)
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,file_count,created_at,updated_at) VALUES('qa','搜索验收库',?,451,'2026-09-07','2026-09-07')", (str(qa / "audio"),))
        connection.executemany("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES('qa',?,?,?,'wav',?,1,1,'2026-09-07')",
            [(str(qa / "audio" / f"tone-{index:04}.wav"), f"tone-{index:04}.wav", f"tone-{index:04}", str(qa / "audio")) for index in range(451)])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(data),
        WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}", TEMP=str(qa), TMP=str(qa))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    executable = portable / "SFX Desk Personal.exe"
    app = subprocess.Popen([str(executable)], cwd=portable, env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    owned = [root]
    report = {"qaRoot": str(qa), "dataRoot": str(data), "applicationSha256": sha256(executable),
        "workerSha256": sha256(portable / "resources/worker/sfx-worker.exe"), "passed": False}
    try:
        with sync_playwright() as playwright:
            browser = None
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                assert app.poll() is None, "Owned QA app exited"
                try:
                    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=1500)
                    break
                except Exception:
                    time.sleep(.3)
            assert browser is not None
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=45000)
            page.set_default_timeout(60000)
            page.wait_for_url("**tauri**")
            panel = page.locator("main.workspace")
            panel.get_by_role("button", name="选择 tone-0000.wav", exact=True).wait_for()

            def request(method, params=None):
                return page.evaluate("async ({method, params}) => window.__TAURI_INTERNALS__.invoke('worker_request', {method, params})", {"method": method, "params": params or {}})

            def submit():
                panel.get_by_role("button", name="搜索", exact=True).click()
                panel.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")

            def names():
                return panel.locator(".result-row__name strong").all_text_contents()

            report["health"] = request("health")
            assert report["health"]["files"] == 451 and report["health"]["dataRoot"] == str(data)
            assert panel.get_by_text(re.compile(r"共 451 条 · 当前 1–200")).count() == 1
            panel.get_by_role("button", name="关键词", exact=True).click()
            panel.get_by_label("结果排序", exact=True).select_option("random")
            panel.get_by_role("searchbox").fill("tone")
            submit()
            first = names()
            panel.get_by_role("searchbox").fill("unsubmitted-query")
            panel.get_by_label("结果排序", exact=True).select_option("duration")
            panel.get_by_role("button", name="下一页", exact=True).click()
            panel.get_by_text(re.compile(r"共 451 条 · 当前 201–400")).wait_for()
            second = names()
            assert len(first) == len(second) == 200 and not set(first) & set(second)
            panel.get_by_role("button", name="上一页", exact=True).click()
            panel.get_by_text(re.compile(r"共 451 条 · 当前 1–200")).wait_for()
            assert names() == first
            report["stableRandomPagination"] = True
            panel.get_by_label("在当前全部结果内搜索", exact=True).check()
            panel.get_by_label("结果排序", exact=True).select_option("name")
            panel.get_by_role("searchbox").fill('"tone-0450.wav"')
            submit()
            panel.get_by_text(re.compile("结果内搜索：上次全部 451 条")).wait_for()
            assert names() == ["tone-0450.wav"]
            panel.get_by_text("标签、列表与更多筛选 / 保存搜索", exact=True).click()
            panel.get_by_label("保存搜索名称", exact=True).fill("搜索验收")
            assert panel.get_by_role("button", name="保存本次搜索", exact=True).is_disabled()
            page.screenshot(path=str(project / "reports/search-workspace-2026-09-07.png"))
            report["refinedWholeSnapshot"] = True
            report["scopedSaveDisabled"] = True
            panel.get_by_label("在当前全部结果内搜索", exact=True).uncheck()
            panel.get_by_role("searchbox").fill("tone")
            submit()
            panel.get_by_role("button", name="保存本次搜索", exact=True).click()
            page.get_by_text("已保存本次搜索条件，可在素材管理中恢复", exact=True).wait_for()
            saved = request("organization")["savedSearches"][0]
            assert saved["options"]["query"] == "tone" and saved["options"]["sort"] == "name"
            page.reload()
            page.get_by_role("button", name="素材管理", exact=True).click()
            saved_section = page.locator("main.organization-workspace details").filter(has=page.get_by_text("保存的搜索", exact=True))
            if saved_section.get_attribute("open") is None:
                saved_section.get_by_text("保存的搜索", exact=True).click()
            saved_section.locator(".saved-search-row").get_by_role("button", name=re.compile("^搜索验收")).click()
            expect(panel.get_by_label("结果排序")).to_have_value("name")
            panel.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
            assert panel.get_by_label("结果排序").input_value() == "name"
            assert not panel.get_by_label("在当前全部结果内搜索").is_checked()
            assert names()[0] == "tone-0000.wav"
            report["savedSortRestored"] = True
            for unused in range(9):
                request("search", {"mode": "keyword", "limit": 1})
            panel.get_by_role("button", name="下一页", exact=True).click()
            panel.get_by_role("alert").filter(has_text="过期").wait_for()
            assert names()[0] == "tone-0000.wav"
            report["expiredPageFailsClosed"] = True
            submit()
            assert not panel.get_by_role("alert").count()
            report["layout"] = page.evaluate("({width: innerWidth, scrollWidth: document.documentElement.scrollWidth})")
            assert report["layout"]["scrollWidth"] <= report["layout"]["width"]
            report["passed"] = True
            owned.extend(root.children(recursive=True))
            browser.close()
    finally:
        if app.poll() is None:
            owned.extend(root.children(recursive=True))
            root.kill()
            app.wait(timeout=20)
        _, alive = psutil.wait_procs(owned, timeout=15)
        report["remainingOwnedPids"] = [process.pid for process in alive if process.is_running()]
        report["passed"] = report["passed"] and not report["remainingOwnedPids"]
        (project / "reports" / f"search-ui-{args.report_date}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert report["passed"], report


if __name__ == "__main__":
    main()

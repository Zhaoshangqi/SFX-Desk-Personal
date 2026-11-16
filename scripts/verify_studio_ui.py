import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:9224", timeout=30000)
        page = next(page for context in browser.contexts for page in context.pages if "tauri" in page.url)
        page.set_default_timeout(90000)
        page.get_by_role("searchbox", name="搜索音效").wait_for()
        page.get_by_text("AI 向量 157,518 / 157,738").wait_for()
        page.get_by_role("button", name="CLAP 语义").click()
        page.get_by_role("searchbox").fill("一个沉重的金属门猛地关上")
        page.get_by_role("button", name="搜索", exact=True).click()
        page.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
        translation = page.locator(".translation-preview").inner_text()
        assert "door" in translation.lower(), translation
        page.get_by_role("button", name="选择 ").first.click()
        source_path = Path(page.locator(".detail-list div").filter(has=page.get_by_text("路径", exact=True)).locator("dd").inner_text())
        before = hashlib.file_digest(source_path.open("rb"), "sha256").hexdigest()
        page.get_by_role("button", name="效果与分层", exact=False).click()
        page.get_by_role("button", name="新建项目", exact=True).click()
        page.get_by_text("回到搜索，选择素材后点击“加入分层”。原始音频始终只读。", exact=True).wait_for()
        page.get_by_role("button", name="搜索工作台", exact=False).click()
        page.get_by_role("button", name="加入分层", exact=True).click()
        page.get_by_label("层名称", exact=True).wait_for()
        page.get_by_label("项目名称", exact=True).fill("个人版分层验收 " + datetime.now().strftime("%H%M%S"))
        page.get_by_label("裁切终点", exact=True).fill("1")
        page.get_by_label("偏移 (秒)", exact=True).fill("0.25")
        page.get_by_label("层增益 (dB)", exact=True).fill("-6")
        page.get_by_label("添加效果", exact=True).select_option("lowpass")
        page.get_by_role("button", name="添加效果", exact=True).click()
        page.get_by_label("截止频率 (Hz)", exact=True).fill("6000")
        page.get_by_role("button", name="渲染并试听", exact=True).click()
        page.get_by_text("渲染完成", exact=False).wait_for()
        audio = page.get_by_label("分层渲染试听", exact=True)
        audio.wait_for()
        audio.evaluate("audio => audio.play()")
        page.wait_for_function("document.querySelector('audio[aria-label=\"分层渲染试听\"]')?.currentTime > .15")
        audio.evaluate("audio => audio.pause()")
        report = {"applicationSha256": hashlib.file_digest((project / "portable/SFX Desk Personal/SFX Desk Personal.exe").open("rb"), "sha256").hexdigest(),
                  "workerSha256": hashlib.file_digest((project / "portable/SFX Desk Personal/resources/worker/sfx-worker.exe").open("rb"), "sha256").hexdigest(),
                  "translation": translation, "source": str(source_path), "sourceUnchanged": before == hashlib.file_digest(source_path.open("rb"), "sha256").hexdigest(),
                  "projectName": page.get_by_label("项目名称", exact=True).input_value(), "status": page.locator(".studio-heading small").inner_text(),
                  "audio": audio.evaluate("audio => ({duration: audio.duration, currentTime: audio.currentTime, readyState: audio.readyState})"),
                  "alerts": page.get_by_role("alert").all_text_contents(), "layout": page.evaluate("({width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth, scrollHeight: document.documentElement.scrollHeight})")}
        page.screenshot(path=str(project / "reports/studio-workspace-2026-09-07.png"))
        page.reload()
        page.get_by_role("button", name="效果与分层", exact=False).click()
        page.get_by_label("项目名称", exact=True).wait_for()
        page.wait_for_function("document.querySelector('input[aria-label=\"项目名称\"]')?.value === " + json.dumps(report["projectName"]))
        assert page.get_by_label("偏移 (秒)", exact=True).input_value() == "0.25"
        assert page.get_by_label("截止频率 (Hz)", exact=True).input_value() == "6000"
        report["reloadRestored"] = True
        (project / "reports/studio-ui-2026-09-07.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
        assert report["sourceUnchanged"] and not report["alerts"], report
        assert report["layout"]["scrollWidth"] <= report["layout"]["width"], report
        browser.close()


if __name__ == "__main__":
    main()

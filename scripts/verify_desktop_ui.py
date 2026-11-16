import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    project = Path(__file__).resolve().parents[1]
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:9224", timeout=30000)
        page = next(page for context in browser.contexts for page in context.pages if "tauri" in page.url)
        page.set_default_timeout(60000)
        page.get_by_role("searchbox", name="搜索音效").wait_for()
        page.get_by_text("AI 向量 157,518 / 157,738").wait_for()
        page.get_by_role("button", name="CLAP 语义").click()
        page.get_by_role("searchbox").fill("A large fireball whooshes past")
        page.get_by_role("button", name="搜索", exact=True).click()
        page.get_by_role("button", name="搜索中", exact=True).wait_for(state="hidden")
        page.get_by_role("button", name="选择 FIREWhsh_Fire Medium Short Wind 01_B00M_ONE.wav").wait_for()
        page.get_by_role("button", name="选择 FIREWhsh_Fire Medium Short Wind 01_B00M_ONE.wav").click()
        selected_name = page.locator(".player-copy strong").inner_text()
        player = page.get_by_label("音频预览")
        player.wait_for()
        page.wait_for_function("document.querySelector('audio')?.readyState >= 2", timeout=60000)
        player.evaluate("audio => audio.play()")
        page.wait_for_function("document.querySelector('audio')?.currentTime > 0.15", timeout=30000)
        player.evaluate("audio => audio.pause()")
        report = {"title": page.title(), "url": page.url, "selectedName": selected_name, "resultCount": page.get_by_role("listitem").count(),
                  "audio": player.evaluate("audio => ({duration: audio.duration, currentTime: audio.currentTime, readyState: audio.readyState, src: audio.currentSrc})"),
                  "alerts": page.get_by_role("alert").all_text_contents(),
                  "layout": page.evaluate("({scrollWidth: document.documentElement.scrollWidth, width: innerWidth, scrollHeight: document.documentElement.scrollHeight, height: innerHeight})")}
        page.screenshot(path=str(project / "reports/desktop-workspace-2026-09-07.png"))
        (project / "reports/desktop-ui-2026-09-07.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report), flush=True)
        assert not report["alerts"], report
        assert report["layout"]["scrollWidth"] <= report["layout"]["width"], report
        browser.close()


if __name__ == "__main__":
    main()

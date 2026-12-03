"""Exercise native diagnostics against an isolated, worker-less desktop fixture."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-ready", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.drive.upper() == "C:" or not output.is_absolute():
        raise ValueError("Verification output must be on a non-C drive")
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(args.url)
        page = next(page for context in browser.contexts for page in context.pages if page.url == "http://tauri.localhost/")
        page.set_default_timeout(15000)
        if not page.get_by_label("后台诊断", exact=True).is_visible():
            page.get_by_role("button", name="管理素材库与索引", exact=True).click()
        def invoke(command, params=None):
            return page.evaluate("async ({command, params}) => { try { return {ok:true, value:await window.__TAURI_INTERNALS__.invoke(command, params)}; } catch(error) {return {ok:false, error};} }", {"command": command, "params": params or {}})

        if args.expect_ready:
            page.wait_for_function("async () => (await window.__TAURI_INTERNALS__.invoke('worker_diagnostics')).worker.state === 'ready'", timeout=120000)
        page.get_by_role("button", name="刷新后台诊断").click()
        page.get_by_text("后台已就绪" if args.expect_ready else "后台运行文件缺失", exact=True).wait_for()
        failures = [] if args.expect_ready else [invoke("worker_request", {"method": "health", "params": {}}) for _ in range(4)]
        assert all(not item["ok"] and item["error"]["code"] == "worker_runtime_missing" for item in failures)
        status = invoke("worker_diagnostics")
        assert status["ok"], status
        if args.expect_ready:
            assert status["value"]["worker"]["state"] == "ready", status
        else:
            assert status["value"]["worker"]["recentStarts"] == 0, status
        receipt = invoke("export_diagnostics", {"directory": str(output)})
        assert receipt["ok"], receipt
        exported = Path(receipt["value"]["path"])
        report_text = exported.read_text(encoding="utf-8")
        report = json.loads(report_text)
        assert report["schemaVersion"] == 1
        assert report["worker"]["currentFailureCode"] == (None if args.expect_ready else "worker_runtime_missing")
        assert len(report_text.encode("utf-8")) <= 256 * 1024
        assert str(output).replace("\\", "\\\\") not in report_text
        rejected = invoke("export_diagnostics", {"directory": "C:\\Windows"})
        assert not rejected["ok"], rejected
        layouts = []
        for width, height in [(1440, 900), (1024, 680)]:
            page.set_viewport_size({"width": width, "height": height})
            panel = page.get_by_label("后台诊断", exact=True)
            panel.scroll_into_view_if_needed()
            metrics = panel.evaluate("element => ({width:element.clientWidth, scrollWidth:element.scrollWidth, buttons:[...element.querySelectorAll('button')].map(x=>({width:x.clientWidth,scrollWidth:x.scrollWidth}))})")
            assert metrics["scrollWidth"] <= metrics["width"], metrics
            assert all(item["scrollWidth"] <= item["width"] for item in metrics["buttons"]), metrics
            page.screenshot(path=str(output / f"native-diagnostics-{width}.png"))
            layouts.append({"viewport": [width, height], "metrics": metrics})
        evidence = {"nativeStatus": status["value"], "exportReceipt": receipt["value"], "cDriveRejected": True,
                    "repeatedMissingRequests": len(failures), "layouts": layouts,
                    "boundary": "Isolated empty profile; real native IPC/export; directory chooser not automated; no search, listening or DAW validation."}
        (output / "verification.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    main()

import argparse
import ctypes
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf
from playwright.sync_api import expect, sync_playwright

from verify_organization_ui import sha256


def clipboard_paths():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
    shell32.DragQueryFileW.restype = ctypes.c_uint
    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        handle = user32.GetClipboardData(15)
        assert handle, "Expected a native CF_HDROP clipboard object"
        count = shell32.DragQueryFileW(handle, 0xFFFFFFFF, None, 0)
        paths = []
        for index in range(count):
            size = shell32.DragQueryFileW(handle, index, None, 0)
            buffer = ctypes.create_unicode_buffer(size + 1)
            shell32.DragQueryFileW(handle, index, buffer, size + 1)
            paths.append(buffer.value)
        return paths
    finally:
        user32.CloseClipboard()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-open", action="store_true")
    parser.add_argument("--core-only", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    portable = project / "portable/SFX Desk Personal"
    qa = project / ".cache" / ("waveform-ui-" + uuid.uuid4().hex)
    data, source_root = qa / "data", qa / "audio"
    data.mkdir(parents=True)
    source_root.mkdir()
    source = source_root / "Waveform_QA_96k_4ch.wav"
    sample_rate = 96000
    positions = np.arange(sample_rate * 4, dtype=np.float32) / sample_rate
    samples = np.column_stack([np.sin(positions * 2 * np.pi * frequency) * .05 for frequency in (220, 330, 440, 550)])
    sf.write(source, samples, sample_rate, subtype="FLOAT")
    before = sha256(source)
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,file_count,created_at,updated_at) VALUES('qa','Waveform QA',?,1,'2026-09-08','2026-09-08')", (str(source_root),))
        connection.execute("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES('qa',?,?,?,'wav',?,?,?,'2026-09-08')", (str(source), source.name, source.stem, str(source_root), source.stat().st_size, source.stat().st_mtime_ns))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = dict(os.environ, SFX_DESK_DATA_ROOT=str(data), WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port}", TEMP=str(qa), TMP=str(qa))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    executable = portable / "SFX Desk Personal.exe"
    app = subprocess.Popen([str(executable)], cwd=portable, env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    owned = [root]
    report = {"qaRoot": str(qa), "dataRoot": str(data), "source": str(source), "appPid": app.pid, "port": port,
        "applicationSha256": sha256(executable), "workerSha256": sha256(portable / "resources/worker/sfx-worker.exe"), "scope": "waveform-and-persistent-clip" if args.core_only else "waveform-clip-and-native-clipboard", "passed": False}
    keep = False
    try:
        with sync_playwright() as playwright:
            browser = None
            deadline = time.monotonic() + 60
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
            page.set_default_timeout(60000)
            page.wait_for_url("**tauri**")
            page.get_by_role("button", name="选择 " + source.name, exact=True).click()
            waveform = page.get_by_label("音频波形", exact=True)
            waveform.wait_for()
            expect(waveform.locator(".waveform-channel")).to_have_count(4)
            frame = waveform.locator("..")
            assert frame.evaluate("""frame => {
                const bounds = frame.getBoundingClientRect();
                const bottom = bounds.top + frame.clientTop + frame.clientHeight;
                return bounds.height === 98 && frame.scrollHeight === frame.clientHeight &&
                    [...frame.querySelectorAll('.waveform-channel')].every(row =>
                        row.getBoundingClientRect().bottom <= bottom + .1);
            }"""), "All four source channels must be visible inside the unchanged waveform frame"
            bounds = waveform.bounding_box()
            assert bounds
            page.mouse.move(bounds["x"] + bounds["width"] * .25, bounds["y"] + 30)
            page.mouse.down()
            page.mouse.move(bounds["x"] + bounds["width"] * .75, bounds["y"] + 30, steps=10)
            page.mouse.up()
            start = page.get_by_label("选区起点（秒）")
            end = page.get_by_label("选区终点（秒）")
            assert abs(float(start.input_value()) - 1) < .02
            assert abs(float(end.input_value()) - 3) < .02
            start.fill("1")
            end.fill("3")
            expect(page.get_by_role("button", name="拖动选区到 DAW", exact=True)).to_be_enabled()
            manifests = list((data / "exports/clips").glob("*/artifact.json"))
            manifest = next(json.loads(path.read_text(encoding="utf-8")) for path in reversed(sorted(manifests, key=lambda path: path.stat().st_mtime_ns)) if json.loads(path.read_text(encoding="utf-8"))["startFrame"] == 96000 and json.loads(path.read_text(encoding="utf-8"))["endFrame"] == 288000)
            clip_path = Path(manifest["path"])
            output, actual_rate = sf.read(clip_path, dtype="float32", always_2d=True)
            assert actual_rate == 96000 and output.shape == (192000, 4)
            np.testing.assert_array_equal(output, samples[96000:288000])
            page.get_by_label("循环选区", exact=True).check()
            page.get_by_role("button", name="播放选区", exact=True).click()
            region = page.get_by_label("选区音频预览", exact=True)
            page.wait_for_function("document.querySelector('audio[aria-label=\"选区音频预览\"]')?.currentTime > .2")
            assert region.evaluate("audio => audio.duration === 2 && audio.loop && !audio.paused")
            region.evaluate("audio => { window.__regionLooped = false; window.__lastRegionTime = audio.currentTime; audio.addEventListener('timeupdate', () => { if (audio.currentTime < window.__lastRegionTime) window.__regionLooped = true; window.__lastRegionTime = audio.currentTime; }); }")
            page.wait_for_function("window.__regionLooped === true", timeout=10000)
            page.get_by_role("button", name="停止", exact=True).click()
            page.get_by_role("button", name="放大选区", exact=True).click()
            assert waveform.locator("svg").get_attribute("viewBox") == "150 0 300 60"
            page.get_by_role("button", name="显示全波形", exact=True).click()
            report.update(clip=manifest, sampleExact=True, loopTransport=True, pointerSelection=True)
            if not args.core_only:
                print("Waveform, exact clip and bounded loop passed; testing native clipboard", flush=True)
                page.get_by_role("button", name="复制裁剪片段", exact=True).click()
                page.wait_for_function("document.querySelector('.waveform-error') || document.querySelector('.waveform-status')?.textContent.includes('已复制裁剪片段')", timeout=15000)
                report["alerts"] = page.get_by_role("alert").all_text_contents()
                assert not report["alerts"], report["alerts"]
                page.get_by_text("已复制裁剪片段，可在支持文件粘贴的软件中粘贴", exact=True).wait_for()
                paths = clipboard_paths()
                assert [Path(path).resolve() for path in paths] == [clip_path.resolve()]
                report.update(nativeClipboardRequest=True, nativeClipboardPaths=paths)
            else:
                report["nativeClipboardRequest"] = False
            report.update(clip=manifest, sampleExact=True, loopTransport=True, pointerSelection=True,
                sourceUnchanged=sha256(source) == before, layout=page.evaluate("({width:innerWidth,scrollWidth:document.documentElement.scrollWidth})"))
            assert report["sourceUnchanged"] and report["layout"]["scrollWidth"] <= report["layout"]["width"]
            page.screenshot(path=str(project / "reports/waveform-ui-2026-09-08.png"))
            report["passed"] = True
            keep = args.keep_open
            owned.extend(root.children(recursive=True))
            browser.close()
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if not keep and app.poll() is None:
            try:
                owned.extend(root.children(recursive=True))
                root.kill()
            except psutil.NoSuchProcess:
                pass
            app.wait(timeout=20)
        report["exitCode"] = app.poll()
        report["keptOpenForNativeDrop"] = keep
        if not keep:
            _, alive = psutil.wait_procs(owned, timeout=15)
            report["remainingOwnedPids"] = [process.pid for process in alive if process.is_running()]
            report["clipRetainedAfterExit"] = bool(report.get("clip") and Path(report["clip"]["path"]).is_file())
        (project / "reports/waveform-ui-2026-09-08.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (qa / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    assert report["passed"], report
    if not keep:
        assert report["clipRetainedAfterExit"] and not report["remainingOwnedPids"], report


if __name__ == "__main__":
    main()

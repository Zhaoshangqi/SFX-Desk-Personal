import argparse
import base64
import ctypes
from datetime import datetime, timezone
from ctypes import wintypes
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import time
import uuid
import zipfile
from urllib.parse import urlsplit

import psutil
from playwright.sync_api import sync_playwright

from verify_library_progress_ui import OwnedApp


PROJECT = Path(__file__).resolve().parents[1]


def loaded_module_paths(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.K32EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                                               ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    kernel.K32EnumProcessModulesEx.restype = wintypes.BOOL
    kernel.K32GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    kernel.K32GetModuleFileNameExW.restype = wintypes.DWORD
    handle = kernel.OpenProcess(0x0410, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        modules = (wintypes.HMODULE * 4096)()
        needed = wintypes.DWORD()
        if not kernel.K32EnumProcessModulesEx(handle, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
            raise ctypes.WinError(ctypes.get_last_error())
        if needed.value > ctypes.sizeof(modules):
            raise RuntimeError("Loaded-module inventory exceeds verification buffer")
        paths = set()
        for module in modules[:needed.value // ctypes.sizeof(wintypes.HMODULE)]:
            buffer = ctypes.create_unicode_buffer(32768)
            length = kernel.K32GetModuleFileNameExW(handle, module, buffer, len(buffer))
            if not length:
                raise ctypes.WinError(ctypes.get_last_error())
            if length >= len(buffer) - 1:
                raise RuntimeError("Loaded-module path exceeds verification buffer")
            paths.add(buffer.value)
        return sorted(paths)
    finally:
        kernel.CloseHandle(handle)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def chunk(name, value):
    return name + struct.pack("<I", len(value)) + value + b"\0" * (len(value) % 2)


def synthetic_library(qa, package, environment):
    source = qa / "synthetic-library"
    source.mkdir()
    pcm = b"".join(struct.pack("<hh", round(math.sin(index * 2 * math.pi * 440 / 48000) * 3000),
                              round(math.sin(index * 2 * math.pi * 660 / 48000) * 2000)) for index in range(96000))
    xml = b"<BWFXML><USER><DESCRIPTION>Portable synthetic electronic test tone</DESCRIPTION><KEYWORDS>synthetic; portable; tone</KEYWORDS></USER></BWFXML>"
    payload = b"WAVE" + chunk(b"fmt ", struct.pack("<HHIIHH", 1, 2, 48000, 192000, 4, 16)) + chunk(b"iXML", xml) + chunk(b"data", pcm)
    wave = source / "portable-stereo.wav"
    wave.write_bytes(b"RIFF" + struct.pack("<I", len(payload)) + payload)
    converted = subprocess.run([str(package / "resources/models/tools/ffmpeg/ffmpeg.exe"), "-v", "error", "-i", str(wave),
                                "-metadata", "comment=Portable synthetic electronic test tone", str(source / "portable-tone.mp3")],
                               cwd=qa, env=environment, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    assert converted.returncode == 0, converted.stderr
    return source


def restricted_environment(qa, port, preserve_windows_profile=False):
    environment = {name: value for name, value in os.environ.items() if name.upper() in {
        "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA", "ALLUSERSPROFILE", "USERNAME", "USERDOMAIN"}}
    for key, relative in (("USERPROFILE", "user"), ("HOME", "user"), ("APPDATA", "user/Roaming"), ("LOCALAPPDATA", "user/Local"), ("TEMP", "temp"), ("TMP", "temp")):
        directory = qa / relative
        directory.mkdir(parents=True, exist_ok=True)
        environment[key] = str(directory)
    system_root = Path(os.environ["SystemRoot"])
    environment["PATH"] = os.pathsep.join((str(system_root / "System32"), str(system_root)))
    environment.update(SFX_DESK_DATA_ROOT=str(qa / "forbidden-profile"), SFX_MODEL_ROOT=str(qa / "missing-models"),
                       SFX_FFMPEG=str(qa / "missing-ffmpeg.exe"), PYTHONHOME=str(qa / "missing-python"), PYTHONPATH=str(qa / "missing-source"),
                       WEBVIEW2_BROWSER_EXECUTABLE_FOLDER=str(qa / "missing-browser"), WEBVIEW2_USER_DATA_FOLDER=str(qa / "forbidden-webview-data"),
                       SFX_DESK_SOUNDSEEKER_CONFIG=str(qa / "invalid-original-config.json"),
                       WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 --mute-audio",
                       OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    if preserve_windows_profile:
        for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "COMPUTERNAME", "SESSIONNAME", "LOGONSERVER", "PUBLIC"):
            if key in os.environ:
                environment[key] = os.environ[key]
            else:
                environment.pop(key, None)
    return environment


def launch_and_test(package, qa, run, full, preserve_windows_profile=False, cpu_only=False, studio_close=False, reference_preview_supported=True):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    environment = restricted_environment(qa, port, preserve_windows_profile)
    if cpu_only:
        environment["CUDA_VISIBLE_DEVICES"] = "-1"
    expected_data, expected_models = package / "data", package / "resources/models"
    lifecycle_path = expected_data / 'logs/worker-lifecycle.jsonl'
    lifecycle_offset = lifecycle_path.stat().st_size if lifecycle_path.exists() else 0
    report = {"environment": environment, "package": str(package), "passed": False, "cudaDevicesHidden": cpu_only}
    deadline = time.monotonic() + 240
    owned = None
    try:
        with (qa / f"{run}-native.log").open("w", encoding="utf-8") as log:
            owned = OwnedApp({"executable": package / "SFX Desk Personal.exe", "portable": package}, environment, log, deadline)
            with sync_playwright() as playwright:
                browser = None
                connect_deadline = time.monotonic() + 60
                while time.monotonic() < connect_deadline:
                    if owned.process.poll() is not None:
                        raise RuntimeError(f"Owned clean app exited with {owned.process.returncode}")
                    try:
                        report["cdpOwners"] = owned.assert_cdp_owned(port)
                        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=1500)
                        break
                    except Exception as error:
                        report["lastConnectionWait"] = str(error)
                        time.sleep(.2)
                if browser is None:
                    report["listeningPorts"] = [{"address": list(connection.laddr), "pid": connection.pid,
                                                 "owned": bool(connection.pid and owned.contains_pid(connection.pid))}
                                                for connection in psutil.net_connections(kind="tcp")
                                                if connection.status == "LISTEN" and (connection.laddr.port == port or (connection.pid and owned.contains_pid(connection.pid)))]
                    report["processes"] = [process.as_dict(attrs=["pid", "exe", "cmdline"])
                                           for process in [owned.root, *owned.root.children(recursive=True)]]
                    raise TimeoutError("Owned WebView2 CDP did not become ready")
                assert len(browser.contexts) == 1
                context = browser.contexts[0]
                context.set_default_timeout(30000)
                report["blockedNetwork"] = []

                def filter_network(route):
                    if urlsplit(route.request.url).hostname in {"tauri.localhost", "ipc.localhost", "asset.localhost"}:
                        route.continue_()
                    else:
                        report["blockedNetwork"].append(route.request.url)
                        route.abort()

                context.route(re.compile(r"^https?://"), filter_network)
                page = context.pages[0] if context.pages else context.wait_for_event("page")
                page.wait_for_url(re.compile(r"^(https?://tauri\.localhost|tauri://localhost)(/|$)"))
                page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function'")

                def request(method, params=None):
                    return page.evaluate("""async request => {
                      let timer;
                      try { return await Promise.race([
                        window.__TAURI_INTERNALS__.invoke('worker_request', request),
                        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Clean QA RPC deadline')), 90000); })
                      ]); } catch (error) { throw new Error(typeof error === 'string' ? error : JSON.stringify(error)); }
                      finally { clearTimeout(timer); }
                    }""", {"method": method, "params": params or {}})

                health = request("health")
                report["health"] = health
                assert Path(health["dataRoot"]).resolve() == expected_data.resolve()
                assert Path(health["modelRoot"]).resolve() == expected_models.resolve()
                assert Path(health["ffmpeg"]).resolve() == (expected_models / "tools/ffmpeg/ffmpeg.exe").resolve()
                assert not (qa / "forbidden-profile").exists() and not (qa / "forbidden-webview-data").exists()
                report["originalIndexInspection"] = page.evaluate("window.__TAURI_INTERNALS__.invoke('inspect_soundseeker_index')")
                assert report["originalIndexInspection"]["detected"] is False
                webviews = [process for process in owned.root.children(recursive=True) if process.name().lower() == "msedgewebview2.exe"]
                assert webviews and all(Path(process.exe()).resolve().is_relative_to((package / "resources/webview2").resolve()) for process in webviews)
                assert any("--mute-audio" in process.cmdline() for process in webviews)
                report["webviewExecutables"] = sorted({process.exe() for process in webviews})
                if full:
                    assert health["files"] == 0 and health["vectors"] == 0 and health["importedLibraries"] == []
                    report["emptyOrganization"] = request("organization")
                    assert all(not value for value in report["emptyOrganization"].values())
                    assert request("list_search_nodes")["nodes"] == []
                    page.screenshot(path=str(qa / "01-empty-desktop.png"))
                    source = synthetic_library(qa, package, environment)
                    before = {path.name: digest(path) for path in source.iterdir()}
                    job = request("start_scan", {"root": str(source)})
                    while time.monotonic() < deadline:
                        status = next(item for item in request("jobs") if item["id"] == job["jobId"])
                        if status["state"] in {"failed", "cancelled"} or (
                                status["state"] == "completed" and status.get("progress", {}).get("stage") == "completed"):
                            break
                        time.sleep(.2)
                    report["scanJob"] = status
                    assert status["state"] == "completed" and status["progress"]["stage"] == "completed" and status["failed"] == 0
                    assert status["progress"]["vectors"]["written"] == 2 and status["progress"]["ucs"]["written"] == 2
                    assert status["progress"]["metadata"]["description"] >= 1 and status["progress"]["metadata"]["keywords"] >= 1
                    report["translation"] = request("translate_zh_en", {"text": "一个沉重的金属门猛地关上"})
                    assert "door" in report["translation"]["translated"].lower()
                    search = request("search", {"query": "electronic tone", "mode": "semantic"})
                    assert search["total"] == 2 and not search["warning"]
                    report["semanticSearch"] = search
                    reference_source = source / "portable-stereo.wav"
                    upload = request("begin_reference_upload", {"file_name": reference_source.name, "size": reference_source.stat().st_size})
                    offset = 0
                    with reference_source.open("rb") as stream:
                        while block := stream.read(upload["chunkBytes"]):
                            receipt = request("append_reference_upload", {"token": upload["token"], "offset": offset, "data": base64.b64encode(block).decode("ascii")})
                            offset += len(block)
                            assert receipt["offset"] == offset
                    request("seal_reference_upload", {"token": upload["token"]})
                    reference = request("start_reference_upload", {"token": upload["token"]})
                    while reference["state"] not in {"completed", "failed", "cancelled"} and time.monotonic() < deadline:
                        time.sleep(.1)
                        reference = request("external_reference_status", {"job_id": reference["id"]})
                    assert reference["state"] == "completed", reference
                    if reference_preview_supported:
                        reference_preview = request("preview_external_reference", {"job_id": reference["id"]})
                        assert Path(reference_preview["path"]).resolve().is_relative_to(expected_data.resolve())
                        report["externalReference"] = {"state": reference["state"], "preview": reference_preview}
                    else:
                        report["externalReference"] = {"state": reference["state"], "previewSkipped": "Original 0.1.32 GUI does not expose preview_external_reference; backend-only patch retains original GUI"}
                    request("release_reference_upload", {"token": upload["token"]})
                    selected = next(row for row in search["results"] if row["fileName"] == "portable-stereo.wav")
                    preview = request("preview", {"file_id": selected["id"]})
                    assert preview["channels"] == 2 and len(preview["channelPeaks"]) == 2
                    region = request("preview", {"file_id": selected["id"], "phase": "region", "start": .2, "end": 1.5,
                                                  "source_identity": preview["sourceIdentity"]})
                    clip = request("prepare_clip", {"file_id": selected["id"], "start": .2, "end": 1.5,
                                                   "source_identity": preview["sourceIdentity"]})
                    assert Path(region["previewPath"]).is_file() and Path(clip["path"]).is_file()
                    assert Path(clip["path"]).resolve().is_relative_to((expected_data / "exports").resolve())
                    report["region"] = region
                    report["clip"] = clip
                    report["sourceUnchanged"] = before == {path.name: digest(path) for path in source.iterdir()}
                    assert report["sourceUnchanged"]
                    if studio_close:
                        format_source = qa / "format-library"
                        format_source.mkdir()
                        ffmpeg = package / "resources/models/tools/ffmpeg/ffmpeg.exe"
                        for name, encoding in (("probe.aac", ["-c:a", "aac"]), ("probe.ogg", ["-c:a", "libvorbis"]), ("probe-rf64.wav", ["-rf64", "always"])):
                            result = subprocess.run([str(ffmpeg), "-v", "error", "-i", str(source / "portable-stereo.wav"), *encoding,
                                                     "-metadata", "comment=Functional metadata probe", str(format_source / name)],
                                                    env=environment, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                            assert result.returncode == 0, result.stderr
                        format_hashes = {path.name: digest(path) for path in format_source.iterdir()}
                        format_job = request("start_scan", {"root": str(format_source)})
                        while time.monotonic() < deadline:
                            format_status = next(item for item in request("jobs") if item["id"] == format_job["jobId"])
                            if format_status["state"] in {"failed", "cancelled"} or (format_status["state"] == "completed" and format_status.get("progress", {}).get("stage") == "completed"):
                                break
                            time.sleep(.2)
                        assert format_status["state"] == "completed" and format_status["failed"] == 0, format_status
                        filtered = request("search", {"query": "", "mode": "keyword", "filters": {"libraryId": format_job["libraryId"], "extension": "aac", "minDuration": 1, "channels": 2}})
                        assert filtered["total"] == 1, filtered
                        assert filtered["results"][0]["sampleRate"] == 48000
                        tagged = request("search", {"query": "", "mode": "keyword", "filters": {"libraryId": format_job["libraryId"]}})
                        for row in tagged["results"]:
                            if row["extension"] in {"ogg", "wav"}:
                                assert "Functional metadata probe" in row["description"], row
                        removed = request("remove_library", {"library_id": format_job["libraryId"]})
                        assert removed["removed"] and not removed["sourceAudioDeleted"] and not removed["cleanupWarnings"], removed
                        assert format_hashes == {path.name: digest(path) for path in format_source.iterdir()}
                        report["formatMetadataAndRemoval"] = {"files": len(tagged["results"]), "aacFiltered": filtered["total"], "sourceUnchanged": True}
                page.reload(wait_until="domcontentloaded")
                rows = page.locator("button.result-row")
                rows.first.wait_for()
                assert rows.count() == 2
                report["visibleRows"] = rows.count()
                if not full:
                    search = request("search", {"query": "electronic tone", "mode": "semantic"})
                    assert search["total"] == 2 and not search["warning"]
                    report["relocatedSemanticSearch"] = search
                row = page.get_by_role("button", name="选择 portable-stereo.wav", exact=True)
                row.click()
                player = page.locator(".waveform-player")
                player.get_by_role("button", name="停止", exact=True).click()
                player.get_by_role("spinbutton", name="选区起点（秒）").fill("0.2")
                player.get_by_role("spinbutton", name="选区终点（秒）").fill("1.5")
                player.get_by_role("button", name="播放选区", exact=True).click()
                page.wait_for_function("() => { const media=document.querySelector('audio[aria-label=\"选区音频预览\"]'); return media && !media.paused && media.currentTime>0; }")
                player.get_by_role("button", name="暂停", exact=True).click()
                page.wait_for_function("() => [...document.querySelectorAll('audio')].every(media=>media.paused)")
                report["regionPlaybackAndPause"] = True
                report["loadedProcesses"] = []
                for process in [owned.root, *owned.root.children(recursive=True)]:
                    try:
                        modules = sorted({item.path for item in process.memory_maps()})
                        report["loadedProcesses"].append({"exe": process.exe(), "cmdline": process.cmdline(), "modules": modules})
                        assert not any(str(PROJECT).lower() in path.lower() for path in modules)
                        if process.pid == owned.process.pid or process.name().lower() == "sfx-worker.exe":
                            loader_modules = loaded_module_paths(process.pid)
                            report["loadedProcesses"][-1]["loaderModules"] = loader_modules
                            assert not any(str(PROJECT).lower() in path.lower() for path in loader_modules)
                        if process.pid == owned.process.pid:
                            for name in ("vcruntime140.dll", "vcruntime140_1.dll"):
                                matches = [Path(path) for path in loader_modules if Path(path).name.lower() == name]
                                assert matches and all(path.resolve() == (package / name).resolve() for path in matches), (str(package / name), [str(path) for path in matches])
                        if process.name().lower() == "sfx-worker.exe":
                            matches = [Path(path) for path in loader_modules if Path(path).name.lower() == "python311.dll"]
                            assert matches and all(path.resolve() == (package / "resources/worker/_internal/python311.dll").resolve() for path in matches)
                    except psutil.NoSuchProcess:
                        continue
                page.screenshot(path=str(qa / f"{run}-verified.png"))
                if studio_close:
                    page.get_by_role("button", name="效果与分层", exact=False).click()
                    title = page.get_by_label("项目名称", exact=True)
                    title.wait_for()
                    page.wait_for_function("() => { const field = document.querySelector('input[aria-label=\"项目名称\"]'); return field && !field.matches(':disabled'); }")
                    title_text = "close-save-" + uuid.uuid4().hex
                    descendants = owned.root.children(recursive=True)
                    title.fill(title_text)
                    close_started = time.monotonic()
                    owned.windows(close=True)
                    assert time.monotonic() - close_started < .5
                    owned.process.wait(timeout=30)
                    assert owned.process.returncode == 0
                    _, alive = psutil.wait_procs(descendants, timeout=15)
                    assert not alive, [process.pid for process in alive]
                    with sqlite3.connect((expected_data / "app.sqlite3").as_uri() + "?mode=ro", uri=True) as connection:
                        row = connection.execute("SELECT project_json FROM layer_projects WHERE name=?", (title_text,)).fetchone()
                    assert row and json.loads(row[0])["name"] == title_text
                    report["nativeCloseSaved"] = {"name": title_text, "naturalExit": True, "remainingChildrenBeforeCleanup": []}
                report["passed"] = True
                browser.close()
    except Exception as error:
        report["error"] = repr(error)
        raise
    finally:
        closing_at = datetime.now(timezone.utc)
        if owned is not None:
            report["cleanup"] = owned.close()
        (qa / f"{run}-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    assert not report["cleanup"]["remainingOwnedPids"]
    lifecycle = []
    with lifecycle_path.open('rb') as stream:
        stream.seek(lifecycle_offset)
        lines = stream.read().decode('utf-8').splitlines()
    for position, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            lifecycle.append(json.loads(line))
        except json.JSONDecodeError:
            assert position == len(lines) - 1 and report['cleanup']['exitCode'] == 0, line
            report['truncatedShutdownLifecycleRecord'] = line
    failures = [event for event in lifecycle if event['event'] == 'connection_failed']
    assert not any(datetime.fromisoformat(event['time']) < closing_at for event in failures), failures
    report['shutdownLifecycleFailures'] = failures
    (qa / f"{run}-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--preserve-windows-profile", action="store_true")
    arguments = parser.parse_args()
    package_source = arguments.package.resolve()
    assert package_source.is_relative_to(PROJECT / "releases")
    module_spec = importlib.util.spec_from_file_location("portable_packager", PROJECT / "scripts/package-clean-portable.py")
    packager = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(packager)
    manifest = packager.verify(package_source)
    qa = PROJECT.parent / ("sfx-clean-portable-qa-20260911-" + uuid.uuid4().hex[:12])
    assert qa.parent.resolve() == PROJECT.parent.resolve() and not qa.exists()
    qa.mkdir()
    package = qa / "独立 便携包"
    if arguments.archive:
        archive_path = arguments.archive.resolve()
        assert archive_path.is_relative_to(PROJECT / "releases")
        receipt = archive_path.with_suffix(archive_path.suffix + ".sha256").read_text(encoding="utf-8").split()[0]
        assert digest(archive_path) == receipt
        expected = {item["path"] for item in manifest["files"]} | {packager.MANIFEST}
        with zipfile.ZipFile(archive_path) as archive:
            assert len(archive.infolist()) == len(expected)
            assert set(archive.namelist()) == {package_source.name + "/" + name for name in expected}
            for name in sorted(expected):
                destination = package / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(package_source.name + "/" + name) as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target)
        packager.verify(package)
    else:
        shutil.copytree(package_source, package)
    (package / "data-location.json").write_text("invalid author binding must be ignored")
    (qa / "invalid-original-config.json").write_text("invalid original config must not be read")
    print(str(qa), flush=True)
    result = {"scope": "Same Windows host; isolated package and fresh application profile, poisoned developer environment, no real user audio, not a clean VM", "archive": str(arguments.archive) if arguments.archive else None, "runs": []}
    result["windowsProfileEnvironment"] = "Existing Windows account; fresh application profile" if arguments.preserve_windows_profile else "Empty synthetic profile folders"
    try:
        result["runs"].append(launch_and_test(package, qa, "first", True, arguments.preserve_windows_profile))
        destination = qa / "移动后的 软件"
        assert package.resolve().parent == qa.resolve() and destination.parent.resolve() == qa.resolve() and not destination.exists()
        package.rename(destination)
        result["runs"].append(launch_and_test(destination, qa, "relocated", False, arguments.preserve_windows_profile))
        packager.verify(package_source)
        result["deliveredPackageStillClean"] = True
        result["passed"] = True
    except Exception as error:
        result["passed"] = False
        result["error"] = repr(error)
        raise
    finally:
        (qa / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": result.get("passed"), "error": result.get("error"), "report": str(qa / "report.json")}), flush=True)


if __name__ == "__main__":
    main()

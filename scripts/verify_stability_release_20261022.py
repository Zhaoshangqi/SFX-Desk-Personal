import json
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from playwright.sync_api import sync_playwright

from deploy_stability_20261022 import CANDIDATE, CHANGED, QA, ROOT, digest
from verify_library_progress_ui import OwnedApp
from sfx_model_kit.source_io import SourceIOPool


class VisibleOwnedApp(OwnedApp):
    def windows(self, close=False):
        if close:
            super().windows(close=True)


def main():
    database = QA / 'native-data/app.sqlite3'
    if not database.exists():
        with sqlite3.connect(database) as connection:
            connection.executescript((ROOT / 'desktop/src-tauri/src/db/migrations/0001_initial.sql').read_text(encoding='utf8'))
    environment = dict(os.environ, PYTHONPATH='', PYTHONHOME='', SFX_DISABLE_SEARCH_WARMUP='1',
                       CUDA_VISIBLE_DEVICES='-1', TEMP=str(QA), TMP=str(QA))
    audio = QA / 'frozen-source.wav'
    samples = np.random.default_rng(3).normal(size=(4800, 2)).astype(np.float32) * .1
    sf.write(audio, samples, 48000, subtype='FLOAT')
    worker = CANDIDATE / 'resources/worker/sfx-worker.exe'
    payload = json.dumps({'method': 'prepare', 'arguments': {'path': str(audio), 'libraryId': 'qa', 'snapshot': [None, None]}}) + '\n'
    result = subprocess.run([str(worker), '--sfx-isolated-call', 'sfx_model_kit.source_io', 'serve', '{}'],
                            input=payload.encode('utf8'), cwd=QA, env=environment, capture_output=True, timeout=30,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf8', errors='replace'))
    metadata = json.loads(result.stdout)
    assert 'error' not in metadata and metadata['result']['technical']['duration_ms'] == 100, metadata
    decode = json.dumps({'method': 'decode', 'arguments': {'path': str(audio)}}) + '\n'
    result = subprocess.run([str(worker), '--sfx-isolated-call', 'sfx_model_kit.source_io', 'serve', '{}'],
                            input=decode.encode('utf8'), cwd=QA, env=environment, capture_output=True, timeout=30,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf8', errors='replace'))
    header, raw = result.stdout.split(b'\n', 1)
    assert json.loads(header)['binaryBytes'] == 4800 * 4 and len(raw) == 4800 * 4
    expected = samples.mean(axis=1, dtype=np.float32)
    np.testing.assert_array_equal(np.frombuffer(raw, dtype=np.float32).view(np.uint32), expected.view(np.uint32))
    with patch('sfx_model_kit.source_io.isolated_command',
               return_value=[str(worker), '--sfx-isolated-call', 'sfx_model_kit.source_io', 'serve', '{}']):
        with SourceIOPool(timeout=30) as pool:
            pool.request('stat', {'path': str(audio)})
            pid = next(iter(pool.clients.values())).process.pid
            decoded, rate = pool.decode(audio, lambda: None)
            assert rate == 48000 and next(iter(pool.clients.values())).process.pid == pid
            np.testing.assert_array_equal(decoded.view(np.uint32), expected.view(np.uint32))
        assert all(client.process.poll() is not None for client in pool.clients.values())
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    environment['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = f'--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 --mute-audio'
    for key in ('APPDATA', 'LOCALAPPDATA'):
        location = QA / key.lower()
        location.mkdir(exist_ok=True)
        environment[key] = str(location)
    report = {'passed': False, 'frozenMetadataHelper': True, 'frozenAudioExact': True,
              'frozenPersistentHelper': True,
              'files': {name: digest(CANDIDATE / name) for name in CHANGED}}
    owned = None
    try:
        with (QA / 'native.log').open('w', encoding='utf8') as log:
            owned = VisibleOwnedApp({'executable': CANDIDATE / 'SFX Desk Personal.exe', 'portable': CANDIDATE},
                             environment, log, time.monotonic() + 120)
            with sync_playwright() as playwright:
                browser = None
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if owned.process.poll() is not None:
                        raise RuntimeError('Native candidate exited before WebView startup; see native.log')
                    try:
                        owned.assert_cdp_owned(port)
                        browser = playwright.chromium.connect_over_cdp(f'http://127.0.0.1:{port}', timeout=1500)
                        break
                    except Exception:
                        time.sleep(.2)
                if browser is None:
                    raise TimeoutError('Native candidate WebView did not become ready')
                page = browser.contexts[0].pages[0]
                page.wait_for_function("typeof window.__TAURI_INTERNALS__?.invoke === 'function'", timeout=30000)
                health = page.evaluate("() => window.__TAURI_INTERNALS__.invoke('worker_request', {method:'health',params:{}})")
                assert Path(health['dataRoot']).resolve() == (QA / 'native-data').resolve(), health
                assert Path(health['modelRoot']).resolve() == (CANDIDATE / 'resources/models').resolve(), health
                assert health['files'] == 0 and health['vectors'] == 0, health
                page.get_by_role('button', name='库与索引', exact=True).wait_for(timeout=30000)
                report['nativeHealth'] = health
                page.get_by_role('button', name='效果与分层', exact=False).click()
                page.get_by_label('项目名称', exact=True).wait_for(timeout=30000)
                page.wait_for_function("() => {const field=document.querySelector('input[aria-label=\"项目名称\"]');return field&&!field.matches(':disabled');}", timeout=30000)
                owned.stopped.set()
                owned.thread.join(timeout=2)
                callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                owned.user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
                owned.user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                owned.user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
                owned.user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                @callback_type
                def close_owned_main(window, unused):
                    identifier = wintypes.DWORD()
                    owned.user.GetWindowThreadProcessId(window, ctypes.byref(identifier))
                    title = ctypes.create_unicode_buffer(256)
                    owned.user.GetWindowTextW(window, title, len(title))
                    if identifier.value == owned.process.pid and title.value == 'SFX Desk Personal':
                        owned.user.PostMessageW(window, 0x0010, 0, 0)
                    return True
                owned.user.EnumWindows(close_owned_main, 0)
                report['windowMode'] = 'Owned QA main window; no programmatic hiding or repositioning'
                report['nativeExitMethod'] = 'WM_CLOSE to the titled main window only; real frontend save guard and native destroy'
                try:
                    owned.process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    debugger = ROOT / '.cache/exit-debugger/tools/amd64/cdb.exe'
                    captured = subprocess.run([str(debugger), '-nosqm', '-netsyms:no', '-y',
                                               str(ROOT / '.cache/cargo-target/release'), '-p',
                                               str(owned.process.pid), '-c', '~*k;qd'],
                                              env=environment, capture_output=True, timeout=30)
                    (QA / 'explicit-exit-stacks.txt').write_bytes(captured.stdout + captured.stderr)
                    raise
                assert owned.process.returncode == 0
                try:
                    browser.close()
                except Exception:
                    pass
        report['passed'] = True
    finally:
        if owned is not None:
            report['cleanup'] = owned.close()
        (QA / 'native-acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    report['passed'] = report['passed'] and not report['cleanup']['remainingOwnedPids']
    if not report['passed']:
        raise RuntimeError('Native candidate cleanup failed')
    worker_log = ROOT / '.cache/stability-packaged-qa-20261022.log'
    worker_report = None
    for line in worker_log.read_text(encoding='utf8').splitlines():
        path = Path(line.strip())
        if line.strip().endswith('.json') and path.is_file():
            worker_report = path
            break
    if worker_report is None:
        raise ValueError('Packaged worker acceptance report missing')
    evidence = json.loads(worker_report.read_text(encoding='utf8'))
    assert evidence['sourceUnchanged'] and evidence['workerExitCode'] == 0
    assert evidence['workerSha256'] == report['files']['resources/worker/sfx-worker.exe']
    report['packagedWorkerReport'] = str(worker_report)
    (QA / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({'passed': True, 'report': str(QA / 'acceptance.json')}))


if __name__ == '__main__':
    main()

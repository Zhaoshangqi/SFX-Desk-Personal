import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import uuid

from build_worker_patch import ROOT, digest
from verify_clean_portable import launch_and_test


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--resume', type=Path)
    options = parser.parse_args()
    release = ROOT / 'releases/update-v32-20260929'
    installer = release / 'SFX-Desk-Personal-0.1.32-Scan-Update-20260929.exe'
    source = ROOT / 'releases/SFX-Desk-Personal-0.1.32-clean-final'
    manifest = json.loads((release / 'patch-manifest.json').read_text())
    qa = options.resume.resolve(strict=True) if options.resume else ROOT.parent / ('sfx-update-qa-' + uuid.uuid4().hex[:12])
    assert qa.parent == ROOT.parent and qa.name.startswith('sfx-update-qa-')
    target = qa / '旧版 安装目录'
    target.mkdir(parents=True, exist_ok=bool(options.resume))
    changes = {entry['path'] for entry in manifest['changes']}
    for item in ([] if options.resume else source.rglob('*')):
        relative = item.relative_to(source)
        destination = target / relative
        if item.is_dir():
            destination.mkdir(exist_ok=True)
        elif relative.as_posix() in changes or relative.as_posix() == 'SFX Desk Personal.exe' or relative.as_posix().startswith('resources/webview2/'):
            shutil.copyfile(item, destination)
        else:
            os.link(item, destination)
    if options.resume:
        for item in (target / 'resources/webview2').rglob('*'):
            if item.is_file() and item.stat().st_nlink > 1:
                temporary = item.with_name(item.name + '.qa-detach')
                assert not temporary.exists() and temporary.resolve().is_relative_to(target.resolve())
                shutil.copyfile(item, temporary)
                os.replace(temporary, item)
    data = target / 'data'
    data.mkdir(exist_ok=bool(options.resume))
    sentinel = data / 'keep-user-state.txt'
    sentinel.write_text('Preserve existing user state', encoding='utf-8')
    database = data / 'app.sqlite3'
    if not options.resume:
        with sqlite3.connect(database) as connection:
            connection.executescript((source / 'resources/worker/_internal/sfx_model_kit/desktop_initial_schema.sql').read_text(encoding='utf-8'))
            connection.executescript((source / 'resources/worker/_internal/sfx_model_kit/desktop_schema.sql').read_text(encoding='utf-8'))
            connection.execute('CREATE TABLE patch_qa_sentinel(value TEXT)')
            connection.execute("INSERT INTO patch_qa_sentinel VALUES('keep')")
    (qa / 'invalid-original-config.json').write_text('invalid')
    baseline_data = digest(database)
    report = {'passed': False, 'target': str(target), 'scope': 'Isolated released 0.1.32 payload copy; unchanged dependency files hardlinked read-only, changed files independently copied; same host, not clean VM', 'checks': []}
    if options.resume:
        report = json.loads((qa / 'report.json').read_text(encoding='utf-8'))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    def run(name, directory=target, restore=False, succeeds=True):
        if options.resume and name in {entry['name'] for entry in report['checks']}:
            return
        arguments = [str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/DIR=' + str(directory), '/LOG=' + str(qa / (name + '.log')), '/TASKS=' + ('restore' if restore else '')]
        result = subprocess.run(arguments, timeout=300, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert (result.returncode == 0) == succeeds, (name, result.returncode)
        report['checks'].append(dict(name=name, exitCode=result.returncode))
    try:
        run('reject-empty', qa / 'not-an-app', succeeds=False)
        changed = manifest['changes'][0]
        damaged = target / changed['path']
        if not options.resume:
            with damaged.open('ab') as stream:
                stream.write(b'tamper')
            run('reject-modified', succeeds=False)
            shutil.copyfile(source / changed['path'], damaged)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.CreateFileW(str(target / 'SFX Desk Personal.exe'), 0x80000000, 1, None, 3, 0, None)
        assert handle != ctypes.c_void_p(-1).value
        try:
            run('reject-running-lock', succeeds=False)
        finally:
            kernel.CloseHandle(handle)
        run('upgrade')
        for entry in manifest['changes']:
            assert digest(target / entry['path']) == entry['new']
            assert digest(target / 'scan-patch-backup-20260929' / entry['path']) == entry['old']
        assert digest(database) == baseline_data
        run('reject-repeat', succeeds=False)
        full_scan = True
        previous_native = qa / 'upgraded-report.json'
        if options.resume and previous_native.exists():
            previous = json.loads(previous_native.read_text(encoding='utf-8'))
            if previous.get('scanJob', {}).get('state') == 'completed' and previous.get('semanticSearch', {}).get('total') == 2:
                report['initialScanAndSearch'] = {key:previous[key] for key in ('scanJob','semanticSearch','translation')}
                full_scan = False
        report['nativeUpgraded'] = launch_and_test(target, qa, 'upgraded', full_scan, True, reference_preview_supported=False)
        before_restore = digest(database)
        run('rollback', restore=True)
        assert digest(database) == before_restore
        assert sentinel.read_text() == 'Preserve existing user state'
        for entry in manifest['checks']:
            assert digest(target / entry['path']) == entry['old']
        report['nativeRestored'] = launch_and_test(target, qa, 'restored', False, True)
        run('upgrade-again')
        for entry in manifest['changes']:
            assert digest(target / entry['path']) == entry['new']
        with sqlite3.connect(database) as connection:
            assert connection.execute('SELECT value FROM patch_qa_sentinel').fetchone()[0] == 'keep'
        for entry in manifest['checks']:
            assert digest(source / entry['path']) == entry['old']
        report['passed'] = True
    finally:
        (qa / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'passed': report['passed'], 'report': str(qa / 'report.json')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

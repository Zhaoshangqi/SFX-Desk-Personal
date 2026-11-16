import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import uuid
import zipfile
from datetime import datetime
from pathlib import Path


def digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def require_closed():
    command = "@(Get-CimInstance Win32_Process | Where-Object {$_.Name -match 'SFX Desk|sfx-worker' -or $_.ExecutablePath -like 'F:\\SFX-Desk-Personal\\*'}).Count"
    result = subprocess.run(['powershell', '-NoProfile', '-Command', command], capture_output=True, text=True, check=True)
    if result.stdout.strip() != '0':
        raise RuntimeError('Formal app or worker is running')


def main():
    project = Path(__file__).resolve().parents[1]
    formal = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
    parser = argparse.ArgumentParser()
    parser.add_argument('--archive', type=Path, default=project / 'releases/long-resample-update-20261010/SFX-Desk-Personal-Long-Audio-Update-20261010.zip')
    parser.add_argument('--sha256', default='3d3a79a42fdbcbad160b45e606deed2d35b6e947de58703ff83384d3f1fdfe4b')
    arguments = parser.parse_args()
    archive = arguments.archive.resolve(strict=True)
    if not archive.is_relative_to(project / 'releases'):
        raise RuntimeError('Archive must be a staged project release')
    manifest = json.loads(archive.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    archive_hash = arguments.sha256
    if digest(archive) != archive_hash:
        raise RuntimeError('Archive hash mismatch')
    require_closed()
    worker = formal / 'resources/worker'
    actual_paths = {path.relative_to(worker).as_posix() for path in worker.rglob('*') if path.is_file()}
    if actual_paths != set(manifest['baselineFiles']):
        raise RuntimeError('Dependency inventory mismatch')
    for relative, expected in manifest['baselineFiles'].items():
        if digest(worker / relative) != expected:
            raise RuntimeError('Baseline mismatch: ' + relative)
    model_manifest = formal / 'resources/models/manifest.json'
    if digest(model_manifest) != manifest['modelManifestSha256']:
        raise RuntimeError('Model identity mismatch')
    allowed = {'resources/worker/_internal/base_library.zip', 'resources/worker/sfx-worker.exe', 'resources/worker/sfx-worker.pkg'}
    if {record['path'] for record in manifest['changedFiles']} != allowed:
        raise RuntimeError('Unexpected replacement scope')
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
    staging = project / '.cache' / ('formal-deploy-' + stamp)
    staging.mkdir(parents=True)
    backup = Path('F:/SFX-Desk-Personal/backups') / ('scan-speed-update-' + stamp)
    backup.mkdir(parents=True)
    with zipfile.ZipFile(archive) as bundle:
        if bundle.testzip() is not None or json.loads(bundle.read('manifest.json')) != manifest:
            raise RuntimeError('Archive integrity failure')
        for record in manifest['changedFiles']:
            destination = staging / record['path']
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(bundle.read(record['path']))
            if digest(destination) != record['sha256']:
                raise RuntimeError('Staged payload mismatch')
            saved = backup / record['path']
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(formal / record['path'], saved)
            if digest(saved) != record['baselineSha256']:
                raise RuntimeError('Backup mismatch')
    database = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
    before_database = digest(database)
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as source:
        counts = {table: source.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in ('libraries', 'audio_files', 'vector_rows')}
        with sqlite3.connect(backup / 'app.sqlite3') as destination:
            source.backup(destination)
            if destination.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Database backup integrity failure')
    print(json.dumps({'backup': str(backup), 'counts': counts, 'state': 'backed_up'}), flush=True)
    require_closed()
    replaced = []
    try:
        for record in manifest['changedFiles']:
            replaced.append(record)
            shutil.copy2(staging / record['path'], formal / record['path'])
            if digest(formal / record['path']) != record['sha256']:
                raise RuntimeError('Installed payload mismatch')
        data = staging / 'smoke-data'
        data.mkdir()
        with sqlite3.connect(data / 'app.sqlite3') as connection:
            connection.executescript((project / 'desktop/src-tauri/src/db/migrations/0001_initial.sql').read_text(encoding='utf-8'))
        environment = dict(os.environ, PYTHONPATH='', PYTHONHOME='', SFX_DISABLE_SEARCH_WARMUP='1', SFX_MODEL_ROOT=str(model_manifest.parent), TEMP=str(staging), TMP=str(staging))
        requests = ''.join(json.dumps({'version': 1, 'id': method, 'method': method, 'params': {}}) + '\n' for method in ('worker_capabilities', 'health'))
        process = subprocess.Popen([str(worker / 'sfx-worker.exe'), '--data', str(data), '--models', str(model_manifest.parent)], cwd=staging, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            stdout, stderr = process.communicate(requests, timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise RuntimeError('Installed worker smoke timed out')
        (staging / 'worker-smoke.log').write_text(stderr, encoding='utf-8')
        responses = {response['id']: response for response in (json.loads(line) for line in stdout.splitlines() if line.strip())}
        if process.returncode != 0 or set(responses) != {'worker_capabilities', 'health'} or any('error' in response for response in responses.values()):
            raise RuntimeError('Installed worker smoke failed: ' + stdout + stderr)
        if responses['health']['result']['files'] != 0:
            raise RuntimeError('Smoke unexpectedly used real data')
        if digest(database) != before_database or digest(model_manifest) != manifest['modelManifestSha256']:
            raise RuntimeError('Production database or model manifest changed')
        for relative, expected in manifest['baselineFiles'].items():
            override = next((record['sha256'] for record in manifest['changedFiles'] if record['path'] == 'resources/worker/' + relative), expected)
            if digest(worker / relative) != override:
                raise RuntimeError('Post-deployment inventory mismatch: ' + relative)
        require_closed()
    except BaseException:
        for record in reversed(replaced):
            shutil.copy2(backup / record['path'], formal / record['path'])
            if digest(formal / record['path']) != record['baselineSha256']:
                raise RuntimeError('Rollback verification failed')
        raise
    receipt = {'status': 'deployed', 'formal': str(formal), 'backup': str(backup), 'archiveSha256': archive_hash, 'changedFiles': manifest['changedFiles'], 'databaseSha256': before_database, 'databaseUnchanged': True, 'modelManifestUnchanged': True, 'counts': counts, 'smokeResponses': responses, 'workerExitCode': process.returncode, 'scanStarted': False, 'nativeUiAcceptance': False}
    report = project / 'reports' / ('scan-effective-deployment-' + stamp + '.json')
    report.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    (backup / 'deployment-receipt.json').write_text(report.read_text(encoding='utf-8'), encoding='utf-8')
    print(json.dumps({'status': 'deployed', 'report': str(report), 'backup': str(backup), 'counts': counts}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

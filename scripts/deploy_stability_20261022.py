import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import uuid


ROOT = Path(__file__).resolve().parents[1]
FORMAL = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
BUILD = ROOT / '.cache/stability-release-20261022/worker-build/gpu-worker-external'
NATIVE = ROOT / '.cache/cargo-target/release/sfx-desk-personal.exe'
CANDIDATE = ROOT / 'portable-candidates/stability-fixes-20261022'
QA = ROOT / '.cache/stability-deployment-20261022'
CHANGED = ['SFX Desk Personal.exe', 'resources/worker/sfx-worker.exe',
           'resources/worker/sfx-worker.pkg', 'resources/worker/_internal/base_library.zip']


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def closed():
    pattern = str(FORMAL) + '\\*'
    command = "$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process | Where-Object {$_.ExecutablePath -like '" + pattern + "'}).Count"
    result = subprocess.run(['powershell.exe', '-NoProfile', '-Command', command],
                            capture_output=True, text=True, check=True)
    if result.stdout.strip() != '0':
        raise RuntimeError('Formal application is running; close it normally before deployment')


def junction(destination, source):
    if destination.exists():
        raise ValueError('Candidate junction already exists')
    subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(destination), str(source)],
                   check=True, capture_output=True)


def stage():
    closed()
    if b'portable distribution is missing bundled' in NATIVE.read_bytes():
        raise ValueError('Configured installation requires a non-portable native build')
    CANDIDATE.mkdir(parents=True, exist_ok=False)
    QA.mkdir(parents=True, exist_ok=True)
    internal = CANDIDATE / 'resources/worker/_internal'
    internal.mkdir(parents=True)
    for source in (FORMAL / 'resources/worker/_internal').iterdir():
        target = internal / source.name
        if source.is_dir():
            junction(target, source)
        else:
            shutil.copy2(source, target)
    junction(CANDIDATE / 'resources/models', FORMAL / 'resources/models')
    if (FORMAL / 'resources/webview2').is_dir():
        junction(CANDIDATE / 'resources/webview2', FORMAL / 'resources/webview2')
    for name in ('vcruntime140.dll', 'vcruntime140_1.dll'):
        shutil.copy2(FORMAL / name, CANDIDATE / name)
    shutil.copy2(NATIVE, CANDIDATE / CHANGED[0])
    for name in ('sfx-worker.exe', 'sfx-worker.pkg'):
        shutil.copy2(BUILD / name, CANDIDATE / 'resources/worker' / name)
    shutil.copy2(BUILD / 'base_library.zip', internal / 'base_library.zip')
    data = QA / 'native-data'
    data.mkdir(exist_ok=True)
    (CANDIDATE / 'data-location.json').write_text(json.dumps({'version': 1, 'dataRoot': str(data)}), encoding='utf8')
    manifest = {'candidate': str(CANDIDATE), 'files': {name: digest(CANDIDATE / name) for name in CHANGED},
                'formalBefore': {name: digest(FORMAL / name) for name in CHANGED},
                'configurationSha256': digest(FORMAL / 'data-location.json'),
                'modelManifestSha256': digest(FORMAL / 'resources/models/manifest.json')}
    (QA / 'staging.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print(json.dumps(manifest, indent=2))


def deploy():
    closed()
    manifest = json.loads((QA / 'staging.json').read_text(encoding='utf8'))
    acceptance = json.loads((QA / 'acceptance.json').read_text(encoding='utf8'))
    if not acceptance.get('passed') or acceptance['files'] != manifest['files']:
        raise ValueError('Candidate has not passed acceptance')
    for name in CHANGED:
        if digest(CANDIDATE / name) != manifest['files'][name] or digest(FORMAL / name) != manifest['formalBefore'][name]:
            raise ValueError('Candidate or formal baseline changed: ' + name)
    database = Path(json.loads((FORMAL / 'data-location.json').read_text(encoding='utf-8-sig'))['dataRoot']) / 'app.sqlite3'
    if database.resolve() != Path('F:/SFX-Desk-Personal/data/app.sqlite3').resolve():
        raise ValueError('Unexpected formal database')
    protected = [database, FORMAL / 'data-location.json', FORMAL / 'resources/models/manifest.json']
    before = {str(path): digest(path) for path in protected}
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6]
    backup = Path('F:/SFX-Desk-Personal/backups') / ('stability-' + stamp)
    release = ROOT / 'releases' / ('stability-update-' + stamp)
    backup.mkdir(parents=True)
    release.mkdir(parents=True)
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as source:
        counts = {table: source.execute('SELECT count(*) FROM ' + table).fetchone()[0]
                  for table in ('libraries', 'audio_files', 'vector_rows')}
        with sqlite3.connect(backup / 'app.sqlite3') as destination:
            source.backup(destination)
            if destination.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Database backup failed integrity check')
    for name in CHANGED:
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FORMAL / name, target)
        if digest(target) != manifest['formalBefore'][name]:
            raise ValueError('Backup hash mismatch')
        delivered = release / name
        delivered.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CANDIDATE / name, delivered)
        if digest(delivered) != manifest['files'][name]:
            raise ValueError('Release hash mismatch')
    closed()
    replaced = []
    try:
        for name in CHANGED:
            target = FORMAL / name
            temporary = target.with_name(target.name + '.stability-' + stamp)
            shutil.copy2(release / name, temporary)
            replaced.append(name)
            os.replace(temporary, target)
            if digest(target) != manifest['files'][name]:
                raise ValueError('Installed hash mismatch')
        if {str(path): digest(path) for path in protected} != before:
            raise ValueError('Protected profile files changed')
        environment = dict(os.environ, TEMP=str(QA), TMP=str(QA), PYTHONPATH='', PYTHONHOME='')
        request = {'method': 'stat', 'arguments': {'path': str(QA / 'frozen-source.wav')}}
        smoke = subprocess.run([str(FORMAL / 'resources/worker/sfx-worker.exe'), '--sfx-isolated-call',
                                'sfx_model_kit.source_io', 'serve', '{}'],
                               input=(json.dumps(request) + '\n').encode('utf8'), env=environment, cwd=QA,
                               capture_output=True, timeout=30,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if smoke.returncode != 0 or 'result' not in json.loads(smoke.stdout):
            raise RuntimeError('Installed frozen helper failed its isolated smoke test')
    except BaseException:
        for name in reversed(replaced):
            temporary = (FORMAL / name).with_name(Path(name).name + '.rollback-' + stamp)
            shutil.copy2(backup / name, temporary)
            os.replace(temporary, FORMAL / name)
        raise
    receipt = {'passed': True, 'formal': str(FORMAL), 'backup': str(backup), 'release': str(release),
               'installed': manifest['files'], 'protectedUnchanged': before, 'databaseCounts': counts,
               'installedFrozenHelper': True,
               'autoResume': False, 'applicationStarted': False, 'acceptance': acceptance}
    payload = json.dumps(receipt, ensure_ascii=False, indent=2)
    for directory in (backup, release, QA):
        (directory / 'deployment.json').write_text(payload, encoding='utf8')
    print(payload)


def refresh_native():
    closed()
    if b'portable distribution is missing bundled' in NATIVE.read_bytes():
        raise ValueError('Wrong native build mode')
    manifest = json.loads((QA / 'staging.json').read_text(encoding='utf8'))
    shutil.copy2(NATIVE, CANDIDATE / CHANGED[0])
    manifest['files'][CHANGED[0]] = digest(CANDIDATE / CHANGED[0])
    (QA / 'staging.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print(manifest['files'][CHANGED[0]])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('stage', 'refresh-native', 'deploy'))
    arguments = parser.parse_args()
    {'stage': stage, 'refresh-native': refresh_native, 'deploy': deploy}[arguments.action]()

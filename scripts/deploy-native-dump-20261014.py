import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from datetime import datetime

project = Path(__file__).resolve().parent.parent
formal = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
database = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
source = project / '.cache/cargo-target/release/sfx-desk-personal.exe'
target = formal / 'SFX Desk Personal.exe'
configuration = json.loads((formal / 'data-location.json').read_text(encoding='utf-8-sig'))
assert Path(configuration['dataRoot']).resolve() == database.parent.resolve()
assert b'portable distribution is missing bundled' not in source.read_bytes(), (
    'Configured production installation must use custom-protocol without portable-distribution'
)
stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
backup = Path('F:/SFX-Desk-Personal/backups') / f'native-dump-{stamp}'
release = project / 'releases' / f'native-dump-update-{stamp}'

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

protected = [database, formal / 'resources/worker/sfx-worker.exe',
             formal / 'resources/worker/sfx-worker.pkg',
             formal / 'resources/models/manifest.json']
before = {str(path): digest(path) for path in protected}
old_hash = digest(target)
backup.mkdir(parents=True)
release.mkdir(parents=True)
shutil.copy2(target, backup / target.name)
connection = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
snapshot = sqlite3.connect(backup / 'app.sqlite3')
connection.backup(snapshot)
assert snapshot.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
snapshot.close()
connection.close()
shutil.copy2(source, release / target.name)
new_hash = digest(source)
assert digest(release / target.name) == new_hash
staged = formal / 'SFX Desk Personal.exe.native-dump-update'
shutil.copy2(source, staged)
os.replace(staged, target)
after = {str(path): digest(path) for path in protected}
assert before == after, 'Protected production files changed'
assert digest(target) == new_hash
receipt = {'backup': str(backup), 'installed': str(target),
           'oldExeSha256': old_hash, 'newExeSha256': new_hash,
           'protectedBefore': before, 'protectedAfter': after,
           'buildFeatures': ['custom-protocol'],
           'tests': 'configured-mode native library tests passed', 'autoResume': False,
           'dumpDirectory': 'F:/SFX-Desk-Personal/data/logs/worker-dumps',
           'rootCauseFixed': False}
payload = json.dumps(receipt, ensure_ascii=False, indent=2)
(release / 'deployment.json').write_text(payload, encoding='utf-8')
(backup / 'deployment.json').write_text(payload, encoding='utf-8')
archive = shutil.make_archive(str(release), 'zip', release)
print(payload)
print('Patch archive:', archive)

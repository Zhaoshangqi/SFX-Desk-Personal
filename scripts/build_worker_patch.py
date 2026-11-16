import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def plan(old, new):
    manifest = json.loads((old / 'package-manifest.json').read_text(encoding='utf-8'))
    if manifest['build'] != 'clean-installer-20260928-v32':
        raise ValueError('Unsupported baseline')
    entries = {}
    for entry in manifest['files']:
        name = entry['path']
        parts = PurePosixPath(name)
        if parts.is_absolute() or '..' in parts.parts or '\\' in name or ':' in name or name in entries:
            raise ValueError('Unsafe manifest')
        entries[name] = entry
    names = {name for name in entries if name.startswith('resources/worker/')}
    current = {path.relative_to(new).as_posix() for path in (new / 'resources/worker').rglob('*') if path.is_file()}
    if names != current:
        raise ValueError('Runtime dependency set changed; require a full upgrade')
    checks, changes = [], []
    for name in sorted(names | {'SFX Desk Personal.exe'}):
        entry = entries[name]
        if digest(old / name) != entry['sha256']:
            raise ValueError('Baseline damaged: ' + name)
        updated = digest(new / name) if name in names else entry['sha256']
        item = dict(path=name, old=entry['sha256'], new=updated)
        checks.append(item)
        if updated != entry['sha256']:
            changes.append(item)
    return dict(checks=checks, changes=changes, manifest=manifest)


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def main():
    old = ROOT / 'releases/SFX-Desk-Personal-0.1.32-clean-final'
    new = ROOT / 'portable-candidates/vector-throughput-release-20260929'
    output = ROOT / 'releases/update-v32-20260929'
    output.mkdir(exist_ok=True)
    staging = ROOT / '.cache/update-v32-20260929'
    staging.mkdir(exist_ok=True)
    result = plan(old, new)
    updated = copy.deepcopy(result['manifest'])
    updated['build'] += '-scan-patch-20260929'
    for entry in updated['files']:
        if any(change['path'] == entry['path'] for change in result['changes']):
            entry.update(sha256=digest(new / entry['path']), bytes=(new / entry['path']).stat().st_size)
    (staging / 'package-manifest.json').write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding='utf-8')
    result['changes'].append(dict(path='package-manifest.json', old=digest(old / 'package-manifest.json'), new=digest(staging / 'package-manifest.json')))
    result['checks'].append(result['changes'][-1])
    model_manifest = 'resources/models/manifest.json'
    result['checks'].append(dict(path=model_manifest, old=digest(old / model_manifest), new=digest(old / model_manifest)))
    lines = ['procedure InitEntries;', 'begin']
    for change in result['checks']:
        lines.append('  AddCheck(' + ','.join(quote(change[key].replace('/', '\\') if key == 'path' else change[key]) for key in ('path','old','new')) + ');')
    for change in result['changes']:
        lines.append('  AddChange(' + ','.join(quote(change[key].replace('/', '\\') if key == 'path' else change[key]) for key in ('path','old','new')) + ');')
        if change['path'] != 'package-manifest.json':
            target = staging / change['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(new / change['path'], target)
    lines.append('end;')
    (staging / 'entries.iss').write_text('\n'.join(lines), encoding='utf-8-sig')
    (output / 'patch-manifest.json').write_text(json.dumps({key:value for key,value in result.items() if key != 'manifest'}, indent=2), encoding='utf-8')
    subprocess.run([str(ROOT / '.toolchains/inno-setup-7/ISCC.exe'), '/DPayload=' + str(staging), '/DOutput=' + str(output), str(ROOT / 'scripts/worker-update.iss')], check=True)
    installer = output / 'SFX-Desk-Personal-0.1.32-Scan-Update-20260929.exe'
    installer.with_suffix('.exe.sha256').write_text(digest(installer) + '  ' + installer.name + '\n', encoding='ascii')
    print(installer)


if __name__ == '__main__':
    main()

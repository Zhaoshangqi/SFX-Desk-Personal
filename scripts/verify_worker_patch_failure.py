import argparse
import json
from pathlib import Path
import subprocess

from build_worker_patch import ROOT, digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('qa', type=Path)
    args = parser.parse_args()
    qa = args.qa.resolve(strict=True)
    assert qa.parent == ROOT.parent and qa.name.startswith('sfx-update-qa-')
    prior = json.loads((qa / 'report.json').read_text(encoding='utf-8'))
    assert prior['passed']
    target = Path(prior['target'])
    assert target.parent == qa
    output = qa / 'failure-installer'
    output.mkdir()
    subprocess.run([str(ROOT / '.toolchains/inno-setup-7/ISCC.exe'), '/DQAFAILURE=1', '/DPayload=' + str(ROOT / '.cache/update-v32-20260929'), '/DOutput=' + str(output), str(ROOT / 'scripts/worker-update.iss')], check=True, stdout=subprocess.DEVNULL)
    name = 'SFX-Desk-Personal-0.1.32-Scan-Update-20260929.exe'
    good = ROOT / 'releases/update-v32-20260929' / name
    manifest = json.loads((good.parent / 'patch-manifest.json').read_text())
    database = target / 'data/app.sqlite3'
    before = digest(database)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    def run(installer, stage, tasks='', success=True):
        result = subprocess.run([str(installer), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/DIR=' + str(target), '/TASKS=' + tasks, '/LOG=' + str(qa / (stage + '.log'))], timeout=300, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
        assert (result.returncode == 0) == success, (stage, result.returncode)
    run(good, 'fault-prepare-rollback', 'restore')
    run(output / name, 'injected-copy-failure', success=False)
    assert 'QA injected failure' in (qa / 'injected-copy-failure.log').read_text(encoding='utf-8-sig')
    for entry in manifest['checks']:
        assert digest(target / entry['path']) == entry['old']
    assert digest(database) == before
    run(good, 'fault-recovery-upgrade')
    for entry in manifest['changes']:
        assert digest(target / entry['path']) == entry['new']
    prior['injectedFailureAutomaticRollback'] = True
    prior['recoveryUpgrade'] = True
    (qa / 'report.json').write_text(json.dumps(prior, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Fault rollback and recovery passed: ' + str(qa / 'report.json'))


if __name__ == '__main__':
    main()

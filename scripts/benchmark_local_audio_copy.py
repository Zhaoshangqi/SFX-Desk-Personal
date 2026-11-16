from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

import numpy as np

from benchmark_window_ingestion import snapshot


def idle():
    with sqlite3.connect('file:F:/SFX-Desk-Personal/data/app.sqlite3?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone(), 'Production scan active'


def canonical(database, source):
    details, identities, vectors = snapshot(database)
    with sqlite3.connect(database) as connection:
        paths = {identity: Path(path).relative_to(source.resolve()).as_posix() for identity, path in connection.execute('SELECT id,path FROM audio_files')}
    ordered = sorted(range(len(identities)), key=lambda position: paths[identities[position]])
    return sorted((paths[row[0]], *row[1:]) for row in details), [paths[identities[position]] for position in ordered], vectors[ordered]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--resume', type=Path)
    options = parser.parse_args()
    idle()
    reference = json.loads(Path('F:/SFX-Scan-Isolated-QA/window-ingestion-1790734091676852900/report.json').read_text(encoding='utf-8'))
    source = Path(reference['source'])
    files = sorted(source.glob('*.wav'))
    assert len(files) == reference['files'] == 240
    signatures = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in files}
    total = sum(size for size, modified in signatures.values())
    assert shutil.disk_usage('F:/').free > total + 2 * 1024**3
    root = options.resume.resolve() if options.resume else Path('F:/SFX-Scan-Isolated-QA') / ('local-audio-' + str(time.time_ns()))
    assert root.parent == Path('F:/SFX-Scan-Isolated-QA').resolve() and root.name.startswith('local-audio-')
    local = root / 'audio'
    if options.resume is None:
        local.mkdir(parents=True, exist_ok=False)
    report = {'source': str(source), 'copy': str(local), 'files': len(files), 'bytes': total,
              'scope': 'Unmodified source files; verified local copies; fresh isolated index per run; no cache flush; copy/hash verification excluded from ingestion timing; process/UI startup excluded', 'runs': []}
    print('ROOT=' + str(root), flush=True)
    started = time.perf_counter()
    def copy(path):
        destination = local / path.name
        digest = hashlib.sha256()
        with path.open('rb') as incoming, destination.open('xb') as outgoing:
            while block := incoming.read(4 * 1024 * 1024):
                digest.update(block)
                outgoing.write(block)
        assert (path.stat().st_size, path.stat().st_mtime_ns) == signatures[path.name]
        shutil.copystat(path, destination)
        with destination.open('rb') as incoming:
            actual = hashlib.file_digest(incoming, 'sha256').hexdigest()
        assert actual == digest.hexdigest()
        return {'name': path.name, 'bytes': destination.stat().st_size, 'sha256': actual}
    if options.resume:
        previous = json.loads((root / 'report.json').read_text(encoding='utf-8'))
        assert previous['source'] == str(source) and previous['copy'] == str(local)
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        assert {item['name'] for item in manifest} == set(signatures)
        for item in manifest:
            destination = local / item['name']
            assert (destination.stat().st_size, destination.stat().st_mtime_ns) == signatures[item['name']]
            with destination.open('rb') as incoming:
                assert hashlib.file_digest(incoming, 'sha256').hexdigest() == item['sha256']
        report['copy_and_verify_seconds'] = previous['copy_and_verify_seconds']
    else:
        with ThreadPoolExecutor(max_workers=4) as executor:
            manifest = list(executor.map(copy, files))
        report['copy_and_verify_seconds'] = time.perf_counter() - started
    (root / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('COPY_VERIFIED=' + str(report['copy_and_verify_seconds']), flush=True)
    expected = None
    for label, directory in [('network', source), ('local', local), ('local', local), ('network', source)]:
        idle()
        command = [sys.executable, 'scripts/benchmark_window_ingestion.py', '--source', str(directory), '--workers', '4', '--depths', '4', '--groups', '16']
        completed = subprocess.run(command, text=True, encoding='utf-8', capture_output=True)
        (root / f'{len(report["runs"])}-{label}.log').write_text(completed.stdout + completed.stderr, encoding='utf-8')
        completed.check_returncode()
        location = next(line.removeprefix('REPORT=') for line in completed.stdout.splitlines() if line.startswith('REPORT='))
        measured = json.loads(Path(location).read_text(encoding='utf-8'))
        current = canonical(Path(location).parent / '0/app.sqlite3', directory)
        if expected is None:
            expected = current
        assert current[:2] == expected[:2]
        np.testing.assert_array_equal(current[2], expected[2])
        result = {'storage': label, 'report': location, 'run': measured['runs'][0], 'exact_cross_storage_parity': True}
        report['runs'].append(result)
        (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False), flush=True)
    assert signatures == {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in files}
    assert all((local / name).stat().st_size == size for name, (size, modified) in signatures.items())
    report['source_signatures_unchanged'] = True
    (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str(root / 'report.json'), flush=True)


if __name__ == '__main__':
    main()

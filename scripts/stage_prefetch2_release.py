import hashlib
import argparse
import json
import os
from pathlib import Path
import shutil


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', default='.cache/prefetch2-worker-dist/sfx-worker')
    parser.add_argument('--baseline', default='portable-candidates/vector-throughput-release-20260929/resources')
    parser.add_argument('--candidate', default='prefetch2-release-20260929')
    options = parser.parse_args()
    assert options.candidate.replace('-', '').isalnum()
    root = Path(__file__).resolve().parents[1]
    build = root / options.build
    baseline = root / options.baseline
    candidate = root / 'portable-candidates' / options.candidate
    assert not candidate.exists(), 'Refuse to overwrite an existing candidate'
    expected = {str(path.relative_to(baseline / 'worker')) for path in (baseline / 'worker').rglob('*') if path.is_file()}
    actual = {str(path.relative_to(build)) for path in build.rglob('*') if path.is_file()}
    extras = {str(Path('_internal/sfx_model_kit/fast-audio') / name) for name in ('audio.onnx', 'manifest.json')}
    permitted = expected | extras if actual & extras else expected
    assert actual == permitted, {'added': sorted(actual - permitted), 'removed': sorted(permitted - actual)}
    changes = [name for name in sorted(actual & expected) if digest(build / name) != digest(baseline / 'worker' / name)]
    assert set(changes) <= {'sfx-worker.exe', 'sfx-worker.pkg', '_internal\\base_library.zip'} | extras, changes
    shutil.copytree(build, candidate / 'resources/worker')
    for path in (baseline / 'models').rglob('*'):
        if path.is_file():
            destination = candidate / 'resources/models' / path.relative_to(baseline / 'models')
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.link(path, destination)
    receipt = {'candidate': str(candidate), 'files': len(actual), 'changedWorkerFiles': changes,
               'addedWorkerFiles': sorted(actual - expected),
               'pkgSha256': digest(candidate / 'resources/worker/sfx-worker.pkg'),
               'models': 'immutable test-only hardlinks; never modify in candidate'}
    (candidate / 'build-receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()

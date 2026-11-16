import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location('worker_patch', Path(__file__).resolve().parents[1] / 'scripts/build_worker_patch.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def fixture_payload(tmp_path):
    old, new = tmp_path / 'old', tmp_path / 'new'
    for root in (old, new):
        (root / 'resources/worker').mkdir(parents=True)
        (root / 'resources/worker/a').write_bytes(b'old' if root == old else b'new')
    (old / 'SFX Desk Personal.exe').write_bytes(b'gui')
    items = [{'path': str(path.relative_to(old)).replace('\\', '/'), 'bytes': path.stat().st_size, 'sha256': module.digest(path)} for path in old.rglob('*') if path.is_file()]
    (old / 'package-manifest.json').write_text(json.dumps({'build':'clean-installer-20260928-v32', 'files':items}))
    return old, new


def test_delta_contains_only_changed_worker_files(tmp_path):
    old, new = fixture_payload(tmp_path)
    result = module.plan(old, new)
    assert [entry['path'] for entry in result['changes']] == ['resources/worker/a']


def test_rejects_modified_baseline(tmp_path):
    old, new = fixture_payload(tmp_path)
    (old / 'resources/worker/a').write_bytes(b'tampered')
    with pytest.raises(ValueError):
        module.plan(old, new)


def test_rejects_added_or_removed_runtime_dependencies(tmp_path):
    old, new = fixture_payload(tmp_path)
    (new / 'resources/worker/b').write_bytes(b'extra')
    with pytest.raises(ValueError):
        module.plan(old, new)


def test_rejects_unsafe_manifest_paths(tmp_path):
    old, new = fixture_payload(tmp_path)
    manifest = json.loads((old / 'package-manifest.json').read_text())
    manifest['files'][0]['path'] = '../escape'
    (old / 'package-manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        module.plan(old, new)

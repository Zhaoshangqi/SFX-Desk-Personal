import importlib.util
import json
from pathlib import Path
import shutil

project = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('packager', project / 'scripts/package-clean-portable.py')
packager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packager)
baseline = project / 'releases/SFX-Desk-Personal-0.1.32-clean-final'
formal = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
destination = project / 'releases/SFX-Desk-Personal-0.1.34-clean-payload'
app = project / '.cache/cargo-target/release/sfx-desk-personal.exe'
assert b'portable distribution is missing bundled' in app.read_bytes(), 'Complete clean package must use portable-distribution'
assert shutil.disk_usage(project).free > 18_000_000_000, 'Insufficient staging/install verification space'
receipt = packager.verify(baseline)
prefix = 'resources/webview2/'
webview_inventory = {entry['path'][len(prefix):]: entry for entry in receipt['files'] if entry['path'].startswith(prefix)}
worker = formal / 'resources/worker'
worker_hashes = {path.relative_to(worker).as_posix(): packager.digest(path) for path in packager.checked_tree(worker)}
manifest = packager.assemble(
    app=app, worker=worker, models=formal / 'resources/models',
    webview=baseline / 'resources/webview2', destination=destination,
    readme=project / 'docs/installer-v34-start-here.md', license_notes=project / 'LICENSE_NOTES.md',
    runtime_version=receipt['webview2Version'], worker_inventory=set(worker_hashes), webview_inventory=webview_inventory,
)
for name, digest in worker_hashes.items():
    assert packager.digest(destination / 'resources/worker' / name) == digest, name
    assert packager.digest(worker / name) == digest, 'Production worker changed during staging'
manifest.update(build='complete-clean-installer-20261015-v34', installerVersion='0.1.34',
                nativeFeatures=['custom-protocol', 'portable-distribution'],
                debuggerIncluded=False, knownIssue='Intermittent long-running worker termination remains under investigation; correlated Kaspersky events require IT action verification.')
(destination / packager.MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
packager.verify(destination)
print(json.dumps({'payload': str(destination), 'files': len(manifest['files']), 'bytes': sum(entry['bytes'] for entry in manifest['files']), 'workerSha256': worker_hashes['sfx-worker.exe'], 'pkgSha256': worker_hashes['sfx-worker.pkg'], 'nativeSha256': packager.digest(app)}, indent=2))

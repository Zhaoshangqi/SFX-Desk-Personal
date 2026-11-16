import importlib.util
import json
from pathlib import Path
import shutil

project = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('packager', project / 'scripts/package-clean-portable.py')
packager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packager)
payload = project / 'releases/SFX-Desk-Personal-0.1.34-clean-payload'
manifest = packager.verify(payload)
archive = project / '.cache/exit-diagnostic-complete-build-20261013/gpu-worker-external/sfx-worker.pkg'
shutil.copy2(archive, payload / 'resources/worker/sfx-worker.pkg')
shutil.copy2(project / 'docs/installer-v34-start-here.md', payload / 'START-HERE.md')
manifest['cpuOnlyProviderSelectionFixed'] = True
manifest['files'] = [{'path': path.relative_to(payload).as_posix(), 'bytes': path.stat().st_size,
                      'sha256': packager.digest(path)} for path in packager.checked_tree(payload)
                     if path.name != packager.MANIFEST]
(payload / packager.MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
packager.verify(payload)
print(json.dumps({'workerArchiveSha256': packager.digest(archive), 'payload': str(payload)}))

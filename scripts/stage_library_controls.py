import hashlib
import json
from pathlib import Path
import shutil

import onnxruntime as ort

from migrate_formal_ssd import copy_verified
from sfx_model_kit.desktop_store import digest, verify_models
from sfx_model_kit.model_restart import cached_digest, verify_models_cached
from sfx_model_kit.prepared_sessions import binding
from sfx_model_kit.restart_cache import RestartCache


ROOT = Path(__file__).resolve().parents[1]
OLD = Path('F:/SFX-Desk-Personal/app')
TARGET = Path('F:/SFX-Desk-Personal/app-library-controls-v29')
MANIFEST = ROOT / '.cache/library-controls-v29-manifest.json'


def main():
    assert not TARGET.exists(), 'Do not overwrite an existing deployment'
    TARGET.mkdir()
    records = []
    copy_verified(OLD / 'resources/models', TARGET / 'resources/models', records)
    copy_verified(ROOT / '.cache/gpu-worker-dist/sfx-worker', TARGET / 'resources/worker', records)
    for original in OLD.iterdir():
        if original.is_file() and original.suffix.lower() != '.exe' and original.name != 'data-location.json':
            shutil.copy2(original, TARGET / original.name)
            assert digest(original) == digest(TARGET / original.name)
    executable = ROOT / '.cache/cargo-target/release/sfx-desk-personal.exe'
    copied = TARGET / 'SFX Desk Personal.exe'
    shutil.copy2(executable, copied)
    assert digest(executable) == digest(copied)
    records.append(dict(source=str(executable), target=str(copied), sha256=digest(copied)))
    (TARGET / 'data-location.json').write_text(json.dumps(dict(version=1, dataRoot='F:\\SFX-Desk-Personal\\data')), encoding='utf8')
    models = TARGET / 'resources/models'
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    assert ort.__version__ == '1.23.2'
    for relative in ('translation/encoder.onnx', 'translation/decoder.onnx', 'onnx/quantized/clap_text_encoder_f16.onnx'):
        old, new = OLD / 'resources/models' / relative, models / relative
        assert json.loads(old.with_suffix('.prepared.json').read_text(encoding='utf8')) == binding(old, old.with_suffix('.prepared.ort'), options)
        new.with_suffix('.prepared.json').write_text(json.dumps(binding(new, new.with_suffix('.prepared.ort'), options)), encoding='utf8')
    entries = {}
    class Capture:
        def get(self, key):
            return None

        def put(self, key, payload):
            entries[RestartCache(models / 'unused')._key(key)] = dict(payload=payload.decode('utf8'), digest=hashlib.sha256(payload).hexdigest())
    capture = Capture()
    verify_models_cached(models, capture, verify_models)
    translation = models / 'translation'
    manifest = json.loads((translation / 'manifest.json').read_text(encoding='utf8'))
    for name, expected in manifest['files'].items():
        path = (translation / name).resolve(strict=True)
        assert path.is_relative_to(translation.resolve())
        assert cached_digest(path, capture, digest) == expected
    (models / 'verified-installation.json').write_text(json.dumps(dict(version=1, entries=entries)), encoding='utf8')
    files = [dict(path=str(path.relative_to(TARGET)), size=path.stat().st_size, sha256=digest(path)) for path in TARGET.rglob('*') if path.is_file()]
    MANIFEST.write_text(json.dumps(dict(package=str(TARGET), files=files, copyEvidence=records,
        executableSha256=digest(copied), modelSeedEntries=len(entries), liveProfileModified=False), ensure_ascii=False, indent=2), encoding='utf8')
    print(TARGET, flush=True)


if __name__ == '__main__':
    main()

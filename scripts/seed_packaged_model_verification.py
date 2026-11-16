import argparse
import hashlib
import json
from pathlib import Path

from sfx_model_kit.desktop_store import digest, verify_models
from sfx_model_kit.model_restart import cached_digest, verify_models_cached
from sfx_model_kit.restart_cache import RestartCache


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('portable', type=Path)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    package = arguments.portable.resolve()
    if not package.is_relative_to(project / 'portable-candidates'):
        raise ValueError('Only an isolated candidate can be seeded')
    root = package / 'resources/models'
    entries = {}

    class Capture:
        def get(self, binding):
            return None

        def put(self, binding, payload):
            key = RestartCache(root / 'unused')._key(binding)
            entries[key] = dict(payload=payload.decode('utf8'), digest=hashlib.sha256(payload).hexdigest())

    capture = Capture()
    verify_models_cached(root, capture, verify_models)
    translation = root / 'translation'
    manifest = json.loads((translation / 'manifest.json').read_text(encoding='utf8'))
    for name, expected in manifest['files'].items():
        path = (translation / name).resolve(strict=True)
        if not path.is_relative_to(translation.resolve()):
            raise ValueError('Translation path escaped')
        if cached_digest(path, capture, digest) != expected:
            raise ValueError(f'Invalid translation model: {name}')
    target = root / 'verified-installation.json'
    with target.open('x', encoding='utf8') as stream:
        json.dump(dict(version=1, entries=entries), stream)
    print(json.dumps(dict(verified=True, entries=len(entries), path=str(target))), flush=True)


if __name__ == '__main__':
    main()

import hashlib
import json
from pathlib import Path

from .restart_cache import file_identity


class SeededVerificationCache:
    def __init__(self, primary, seed_path):
        self.primary = primary
        self.seed_path = Path(seed_path)

    @property
    def path(self):
        return self.primary.path

    @path.setter
    def path(self, value):
        self.primary.path = value

    def get(self, binding):
        saved = self.primary.get(binding)
        if saved is not None:
            return saved
        try:
            with self.seed_path.open('rb') as stream:
                raw = stream.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                return None
            seed = json.loads(raw)
            if seed.get('version') != 1:
                return None
            entry = seed['entries'].get(self.primary._key(binding))
            if not isinstance(entry, dict) or not isinstance(entry.get('payload'), str):
                return None
            payload = entry['payload'].encode('utf8')
            if hashlib.sha256(payload).hexdigest() == entry.get('digest'):
                return payload
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        return None

    def put(self, binding, payload):
        self.primary.put(binding, payload)


def cached_digest(path, cache, verifier):
    if cache is None:
        return verifier(path)
    binding = ['verified-file-digest-v1', file_identity(path)]
    saved = cache.get(binding)
    if saved is not None and len(saved) == 64 and all(value in b'0123456789abcdef' for value in saved):
        return saved.decode('ascii')
    checksum = verifier(path)
    if file_identity(path) == binding[1]:
        cache.put(binding, checksum.encode('ascii'))
    return checksum


def model_binding(root):
    root = Path(root).resolve()
    raw = (root / 'manifest.json').read_bytes()
    manifest = json.loads(raw)
    expected = {}
    files = []
    for entry in manifest['files']:
        target = (root / entry['relative_path']).resolve(strict=True)
        if not target.is_relative_to(root):
            raise ValueError('Model path escapes its root')
        expected[entry['relative_path']] = entry['sha256']
        files.append(file_identity(target))
    return ['verified-models-v1', hashlib.sha256(raw).hexdigest(), files], expected


def verify_models_cached(root, cache, verifier):
    try:
        binding, expected = model_binding(root)
    except (OSError, ValueError, KeyError, TypeError):
        return verifier(root)
    saved = cache.get(binding)
    if saved is not None:
        try:
            if json.loads(saved) == expected:
                return expected
        except (ValueError, TypeError, UnicodeError):
            pass
    verified = verifier(root)
    if model_binding(root) == (binding, expected) and verified == expected:
        cache.put(binding, json.dumps(verified).encode('utf8'))
    return verified

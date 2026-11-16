import hashlib
import json

from sfx_model_kit.model_restart import SeededVerificationCache
from sfx_model_kit.restart_cache import RestartCache, file_identity


def test_seed_only_hits_exact_verified_identity(tmp_path):
    model = tmp_path / 'model.bin'
    model.write_bytes(b'original')
    binding = ['verified-file-digest-v1', file_identity(model)]
    primary = RestartCache(tmp_path / 'cache.sqlite3')
    payload = hashlib.sha256(b'original').hexdigest().encode()
    seed = tmp_path / 'seed.json'
    seed.write_text(json.dumps({'version': 1, 'entries': {primary._key(binding): {
        'payload': payload.decode(), 'digest': hashlib.sha256(payload).hexdigest()}}}))
    cache = SeededVerificationCache(primary, seed)
    assert cache.get(binding) == payload
    model.write_bytes(b'changed')
    assert cache.get(['verified-file-digest-v1', file_identity(model)]) is None
    seed.write_text('{bad')
    assert SeededVerificationCache(primary, seed).get(binding) is None


def test_bad_seed_payload_is_ignored_and_writes_use_primary(tmp_path):
    primary = RestartCache(tmp_path / 'cache.sqlite3')
    seed = tmp_path / 'seed.json'
    binding = ['test']
    seed.write_text(json.dumps({'version': 1, 'entries': {primary._key(binding): {'payload': 'bad', 'digest': 'wrong'}}}))
    cache = SeededVerificationCache(primary, seed)
    assert cache.get(binding) is None
    cache.put(binding, b'valid')
    assert cache.get(binding) == b'valid'

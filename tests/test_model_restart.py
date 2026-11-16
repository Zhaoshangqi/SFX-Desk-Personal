import json

from sfx_model_kit.restart_cache import RestartCache


def test_verified_models_reuse_proof_and_reverify_changed_files(tmp_path):
    from sfx_model_kit.model_restart import verify_models_cached
    model = tmp_path / 'text.onnx'
    model.write_bytes(b'first')
    (tmp_path / 'manifest.json').write_text(json.dumps({'files': [{'relative_path': 'text.onnx', 'sha256': 'expected'}]}))
    cache = RestartCache(tmp_path / 'cache.sqlite3')
    calls = []

    def verify(root):
        calls.append(root)
        return {'text.onnx': 'expected'}

    assert verify_models_cached(tmp_path, cache, verify) == {'text.onnx': 'expected'}
    assert verify_models_cached(tmp_path, cache, verify) == {'text.onnx': 'expected'}
    assert len(calls) == 1
    model.write_bytes(b'changed length')
    verify_models_cached(tmp_path, cache, verify)
    assert len(calls) == 2


def test_file_digest_cache_rechecks_mutated_content(tmp_path):
    from sfx_model_kit.model_restart import cached_digest
    model = tmp_path / 'weights.bin'
    model.write_bytes(b'first')
    cache = RestartCache(tmp_path / 'cache.sqlite3')
    calls = []

    def digest(path):
        calls.append(path)
        return 'a' * 64 if path.read_bytes() == b'first' else 'b' * 64

    assert cached_digest(model, cache, digest) == 'a' * 64
    assert cached_digest(model, cache, digest) == 'a' * 64
    assert len(calls) == 1
    model.write_bytes(b'second longer')
    assert cached_digest(model, cache, digest) == 'b' * 64
    assert len(calls) == 2

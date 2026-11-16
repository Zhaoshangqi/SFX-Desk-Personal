import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit.fast_audio_session import audio_session, RECIPE


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    source = tmp_path / 'source.onnx'
    source.write_bytes(b'original')
    root = tmp_path / 'fast'
    root.mkdir()
    target = root / 'audio.onnx'
    target.write_bytes(b'derived')
    manifest = dict(version=1, recipe=RECIPE, runtime='1.23.2', source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), artifact_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (root / 'manifest.json').write_text(json.dumps(manifest))
    monkeypatch.setenv('SFX_FAST_AUDIO_ARTIFACT_ROOT', str(root))
    monkeypatch.setenv('SFX_FAST_AUDIO', '1')
    return source, root, manifest


class Session:
    def __init__(self, value=1):
        self.value = value
        self.fail = False

    def get_providers(self):
        return ['CUDAExecutionProvider', 'CPUExecutionProvider']

    def run(self, names, feed):
        if self.fail:
            raise RuntimeError('unsupported GPU kernel')
        return [np.full((1, 512), self.value, dtype=np.float32)]


def factory_pair(source, original=None, derived=None):
    original = original or Session()
    derived = derived or Session()
    calls = []
    def factory(path, **kwargs):
        calls.append((path, kwargs))
        return original if path == str(source) else derived
    return factory, original, derived, calls


def test_verified_artifact_uses_gpu_and_retains_original_identity(prepared):
    source, root, manifest = prepared
    factory, original, derived, calls = factory_pair(source)
    session = audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider', 'CPUExecutionProvider'], factory)
    assert session.optimized
    assert len(calls) == 2
    assert calls[0][1]['provider_options'][0] == {'use_tf32': '0'}
    assert source.read_bytes() == b'original'
    np.testing.assert_array_equal(session.run(['audio_embedding'], {'waveform': np.zeros((1, 480000), np.float32)})[0], np.ones((1, 512), np.float32))


@pytest.mark.parametrize('field,value', [('source_sha256', 'bad'), ('artifact_sha256', 'bad'), ('runtime', '0.0'), ('recipe', 'unknown'), ('version', 2)])
def test_invalid_binding_uses_original(prepared, field, value):
    source, root, manifest = prepared
    manifest[field] = value
    (root / 'manifest.json').write_text(json.dumps(manifest))
    factory, original, derived, calls = factory_pair(source)
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original
    assert len(calls) == 1


@pytest.mark.parametrize('content', ['not json', ' ' * 9000])
def test_bad_manifest_uses_original(prepared, content):
    source, root, manifest = prepared
    (root / 'manifest.json').write_text(content)
    factory, original, derived, calls = factory_pair(source)
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original


@pytest.mark.parametrize('providers,enabled', [(['CPUExecutionProvider'], '1'), (['CUDAExecutionProvider'], '0')])
def test_cpu_or_disabled_does_not_load_fast_artifact(prepared, monkeypatch, providers, enabled):
    source, root, manifest = prepared
    monkeypatch.setenv('SFX_FAST_AUDIO', enabled)
    factory, original, derived, calls = factory_pair(source)
    assert audio_session(source, SimpleNamespace(), providers, factory) is original
    assert len(calls) == 1


@pytest.mark.parametrize('value', [np.nan, np.nextafter(np.float32(1), np.float32(2))])
def test_raw_bit_self_test_rejects_divergent_vectors(prepared, value):
    source, root, manifest = prepared
    factory, original, derived, calls = factory_pair(source, derived=Session(value))
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original


def test_runtime_gpu_failure_switches_to_original(prepared):
    source, root, manifest = prepared
    factory, original, derived, calls = factory_pair(source)
    session = audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory)
    derived.fail = True
    np.testing.assert_array_equal(session.run(['audio_embedding'], {})[0], np.ones((1, 512), np.float32))
    assert not session.optimized


def test_loader_failure_uses_original(prepared):
    source, root, manifest = prepared
    original = Session()
    def factory(path, **kwargs):
        if path != str(source):
            raise RuntimeError('GPU unavailable')
        return original
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original


def test_candidate_cancellation_is_not_hidden_as_fallback(prepared):
    from sfx_model_kit.request_context import RequestCancelled
    source, root, manifest = prepared
    def factory(path, **kwargs):
        if path != str(source):
            raise RequestCancelled()
        return Session()
    with pytest.raises(RequestCancelled):
        audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory)


def test_artifact_removed_during_self_check_uses_original(prepared):
    source, root, manifest = prepared
    candidate = Session()
    run = candidate.run
    def remove(*args, **kwargs):
        (root / 'audio.onnx').unlink(missing_ok=True)
        return run(*args, **kwargs)
    candidate.run = remove
    factory, original, derived, calls = factory_pair(source, derived=candidate)
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original


def test_candidate_without_actual_cuda_uses_original(prepared):
    source, root, manifest = prepared
    candidate = Session()
    candidate.get_providers = lambda: ['CPUExecutionProvider']
    factory, original, derived, calls = factory_pair(source, derived=candidate)
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original


def test_nonfinite_runtime_output_uses_original_for_that_request(prepared):
    source, root, manifest = prepared
    factory, original, derived, calls = factory_pair(source)
    session = audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory)
    derived.value = np.nan
    assert np.isfinite(session.run(['audio_embedding'], {})[0]).all()
    assert session.optimized


def test_frozen_worker_ignores_external_artifact_override(prepared, monkeypatch):
    from sfx_model_kit import fast_audio_session
    source, root, manifest = prepared
    monkeypatch.setattr(fast_audio_session.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(fast_audio_session, '__file__', str(root / 'package' / 'fast_audio_session.py'))
    factory, original, derived, calls = factory_pair(source)
    assert audio_session(source, SimpleNamespace(), ['CUDAExecutionProvider'], factory) is original
    assert len(calls) == 1

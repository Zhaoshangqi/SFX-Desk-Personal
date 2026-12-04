import json
import threading

import onnxruntime as ort
import pytest

from sfx_model_kit import prepared_sessions as prepared


def test_native_pair_loads_concurrently_in_input_order(monkeypatch):
    monkeypatch.setattr(prepared, 'native_enabled', lambda: True)
    barrier = threading.Barrier(2)
    def load(path, options, providers):
        barrier.wait(timeout=5)
        return path
    monkeypatch.setattr(prepared, 'cpu_session', load)
    assert prepared.cpu_session_pair('encoder', 'decoder', None) == ('encoder', 'decoder')


def test_default_pair_retains_serial_loading(monkeypatch):
    monkeypatch.setenv('SFX_NATIVE_CPU_SESSION', '0')
    calls = []
    def load(path, options, providers):
        calls.append(path)
        return path
    monkeypatch.setattr(prepared, 'cpu_session', load)
    assert prepared.cpu_session_pair('encoder', 'decoder', None) == ('encoder', 'decoder')
    assert calls == ['encoder', 'decoder']


def test_failed_pair_joins_and_closes_successful_session(monkeypatch):
    monkeypatch.setattr(prepared, 'native_enabled', lambda: True)
    barrier = threading.Barrier(2)
    closed = []
    class Session:
        def close(self):
            closed.append(True)
    def load(path, options, providers):
        barrier.wait(timeout=5)
        if path == 'encoder':
            raise RuntimeError('broken encoder')
        return Session()
    monkeypatch.setattr(prepared, 'cpu_session', load)
    with pytest.raises(RuntimeError, match='broken encoder'):
        prepared.cpu_session_pair('encoder', 'decoder', None)
    assert closed == [True]


@pytest.mark.parametrize('damage', [None, 'source', 'artifact', 'policy', 'corrupt', 'missing', 'host', 'runtime'])
def test_prepared_graph_binding_and_fallback(tmp_path, monkeypatch, damage):
    source = tmp_path / 'encoder.onnx'
    source.write_bytes(b'original')
    target = source.with_suffix('.prepared.ort')
    target.write_bytes(b'compiled')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    manifest = source.with_suffix('.prepared.json')
    manifest.write_text(json.dumps(prepared.binding(source, target, options)))
    if damage == 'source':
        source.write_bytes(b'changed source')
    elif damage == 'artifact':
        target.write_bytes(b'changed artifact')
    elif damage == 'policy':
        options.intra_op_num_threads = 2
    elif damage == 'corrupt':
        manifest.write_text('invalid')
    elif damage == 'missing':
        target.unlink()
    elif damage == 'host':
        monkeypatch.setattr(prepared.platform, 'node', lambda: 'other-computer')
    elif damage == 'runtime':
        monkeypatch.setattr(ort, '__version__', 'other-runtime')
    calls = []
    monkeypatch.setattr(ort, 'InferenceSession', lambda path, *args, **kwargs: calls.append((path, kwargs)) or path)
    result = prepared.cpu_session(source, options, ['CPUExecutionProvider'])
    assert result == str(target if damage is None else source)
    assert options.graph_optimization_level == ort.GraphOptimizationLevel.ORT_ENABLE_ALL


def test_native_load_failure_uses_original(tmp_path, monkeypatch):
    source = tmp_path / 'encoder.onnx'
    source.write_bytes(b'original')
    target = source.with_suffix('.prepared.ort')
    target.write_bytes(b'compiled')
    options = ort.SessionOptions()
    source.with_suffix('.prepared.json').write_text(json.dumps(prepared.binding(source, target, options)))
    def create(path, *args, **kwargs):
        if path == str(target):
            raise RuntimeError('unsupported graph')
        return path
    monkeypatch.setattr(ort, 'InferenceSession', create)
    assert prepared.cpu_session(source, options, ['CPUExecutionProvider']) == str(source)


def test_bridge_failure_keeps_prepared_python_acceleration(tmp_path, monkeypatch):
    from sfx_model_kit import native_cpu_session
    source = tmp_path / 'encoder.onnx'
    source.write_bytes(b'original')
    target = source.with_suffix('.prepared.ort')
    target.write_bytes(b'compiled')
    options = ort.SessionOptions()
    source.with_suffix('.prepared.json').write_text(json.dumps(prepared.binding(source, target, options)))
    monkeypatch.setattr(prepared, 'native_enabled', lambda: True)
    def failed(*args, **kwargs):
        raise RuntimeError('bridge unavailable')
    monkeypatch.setattr(native_cpu_session, 'NativeCpuSession', failed)
    monkeypatch.setattr(ort, 'InferenceSession', lambda path, **kwargs: path)
    assert prepared.cpu_session(source, options, ['CPUExecutionProvider']) == str(target)


@pytest.mark.parametrize('setting,expected', [('1', True), ('0', False), (None, False)])
def test_owned_buffer_can_be_disabled(tmp_path, monkeypatch, setting, expected):
    from sfx_model_kit import native_cpu_session
    source = tmp_path / 'encoder.onnx'
    source.write_bytes(b'original')
    target = source.with_suffix('.prepared.ort')
    target.write_bytes(b'compiled')
    options = ort.SessionOptions()
    source.with_suffix('.prepared.json').write_text(json.dumps(prepared.binding(source, target, options)))
    monkeypatch.setattr(prepared, 'native_enabled', lambda: True)
    if setting is None:
        monkeypatch.delenv('SFX_NATIVE_MAPPED_MODELS', raising=False)
    else:
        monkeypatch.setenv('SFX_NATIVE_MAPPED_MODELS', setting)
    calls = []
    def create(path, options, **kwargs):
        calls.append(kwargs)
        return 'native'
    monkeypatch.setattr(native_cpu_session, 'NativeCpuSession', create)
    assert prepared.cpu_session(source, options, ['CPUExecutionProvider']) == 'native'
    assert calls == [{'mapped': expected}]

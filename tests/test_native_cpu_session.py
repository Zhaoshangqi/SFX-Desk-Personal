from pathlib import Path
import gc

import numpy as np
import onnxruntime as ort
import pytest

from sfx_model_kit.native_cpu_session import NativeCpuSession


@pytest.fixture
def model():
    return Path(__file__).resolve().parents[1] / 'portable-candidates/prepared-cold-20260923-v25/SFX Desk Personal/resources/models/onnx/quantized/clap_text_encoder_f16.prepared.ort'


@pytest.mark.parametrize('mapped', [False, True])
def test_native_cpu_outputs_match_and_close_is_final(model, mapped):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    reference = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    native = NativeCpuSession(model, options, mapped=mapped)
    gc.collect()
    inputs = dict(input_ids=np.ones((1, 77), dtype=np.int64), attention_mask=np.ones((1, 77), dtype=np.int64))
    try:
        for batch in (1, 2, 3):
            values = {name: np.repeat(value, batch, axis=0) for name, value in inputs.items()}
            actual = native.run(['text_embedding'], values)[0]
            assert actual.tobytes() == reference.run(['text_embedding'], values)[0].tobytes()
        with pytest.raises((ValueError, RuntimeError)):
            native.run(None, dict(input_ids=np.ones((1, 77), dtype=np.float64)))
        assert native.run(None, inputs)[0].tobytes() == reference.run(None, inputs)[0].tobytes()
    finally:
        native.close()
        native.close()
    with pytest.raises(RuntimeError, match='closed'):
        native.run(None, inputs)
    assert native._model_mapping is None
    assert native._model_buffer is None


@pytest.mark.parametrize('data', [b'', b'not an ORT model'])
def test_bad_mapped_model_releases_owner(tmp_path, data):
    path = tmp_path / 'invalid.ort'
    path.write_bytes(data)
    with pytest.raises((ValueError, RuntimeError)):
        NativeCpuSession(path, ort.SessionOptions(), mapped=True)
    path.unlink()


def test_bad_model_is_reported_without_native_crash(tmp_path):
    path = tmp_path / 'broken.ort'
    path.write_bytes(b'not a model')
    with pytest.raises(RuntimeError):
        NativeCpuSession(path, ort.SessionOptions())


def test_parallel_execution_is_not_silently_ignored(model):
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_PARALLEL
    with pytest.raises(ValueError, match='sequential'):
        NativeCpuSession(model, options)

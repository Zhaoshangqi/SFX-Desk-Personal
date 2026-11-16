import numpy as np
import pytest

from scripts.benchmark_cubic_resize import cubic_table, resize_rows, reflect_indices


def test_align_corners_boundaries_and_constant_input():
    indices, coefficients = cubic_table(1001, 1024)
    assert indices.shape == (4, 1024)
    assert coefficients.dtype == np.float32
    assert indices.min() == 0 and indices.max() == 1000
    np.testing.assert_array_equal(coefficients[:, 0], [0, 1, 0, 0])
    np.testing.assert_array_equal(coefficients[:, -1], [0, 1, 0, 0])
    values = np.full((1, 1, 1001, 64), 3, dtype=np.float32)
    resized = resize_rows(values, indices, coefficients)
    assert resized.shape == (1, 1, 1024, 64)
    np.testing.assert_array_equal(resized[:, :, 0], values[:, :, 0])
    np.testing.assert_array_equal(resized[:, :, -1], values[:, :, -1])


def test_matches_original_float32_resize_cpu():
    onnx = pytest.importorskip('onnx')
    import onnxruntime as ort
    from onnx import helper, numpy_helper, TensorProto
    sizes = numpy_helper.from_array(np.array([1, 1, 1024, 64], dtype=np.int64), 'sizes')
    node = helper.make_node('Resize', ['input', '', '', 'sizes'], ['output'], mode='cubic', coordinate_transformation_mode='align_corners', cubic_coeff_a=-.75, exclude_outside=0, antialias=0)
    graph = helper.make_graph([node], 'resize', [helper.make_tensor_value_info('input', TensorProto.FLOAT, [1, 1, 1001, 64])], [helper.make_tensor_value_info('output', TensorProto.FLOAT, [1, 1, 1024, 64])], [sizes])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 20)], ir_version=10)
    session = ort.InferenceSession(model.SerializeToString(), providers=['CPUExecutionProvider'])
    indices, coefficients = cubic_table(1001, 1024)
    generator = np.random.default_rng(42)
    samples = [generator.normal(size=(1, 1, 1001, 64)).astype(np.float32), np.zeros((1, 1, 1001, 64), dtype=np.float32), np.full((1, 1, 1001, 64), -0., dtype=np.float32), generator.uniform(-80, 80, size=(1, 1, 1001, 64)).astype(np.float32)]
    for values in samples:
        expected = session.run(['output'], {'input': values})[0]
        np.testing.assert_array_equal(resize_rows(values, indices, coefficients).view('u4'), expected.view('u4'))


def test_reflect_indices_preserve_endpoint_exclusion():
    np.testing.assert_array_equal(reflect_indices(5, 2), [2, 1, 0, 1, 2, 3, 4, 3, 2])
    indices = reflect_indices(480000, 512)
    assert indices.shape == (481024,)
    np.testing.assert_array_equal(indices[:3], [512, 511, 510])
    np.testing.assert_array_equal(indices[-3:], [479489, 479488, 479487])

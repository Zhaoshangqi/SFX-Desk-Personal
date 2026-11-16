import numpy as np
import pytest

from scripts.audio_batch_pilot import compare_vectors, profile_summary, transform_batch, preserve_weighted_matmul_shapes, restore_original_initializers


def toy_model():
    onnx = pytest.importorskip('onnx')
    from onnx import helper, numpy_helper, TensorProto
    shape = numpy_helper.from_array(np.array([1, 4], np.int64), 'shared_shape')
    weight = numpy_helper.from_array(np.arange(4, dtype=np.float32).reshape(1, 4), 'weight')
    nodes = [helper.make_node('Reshape', ['waveform', 'shared_shape'], ['view']),
             helper.make_node('Reshape', ['weight', 'shared_shape'], ['bias']),
             helper.make_node('Add', ['view', 'bias'], ['audio_embedding'])]
    graph = helper.make_graph(nodes, 'test', [helper.make_tensor_value_info('waveform', TensorProto.FLOAT, [1, 4])],
                              [helper.make_tensor_value_info('audio_embedding', TensorProto.FLOAT, [1, 4])], [shape, weight])
    return helper.make_model(graph, opset_imports=[helper.make_opsetid('', 20)], ir_version=10)


def test_clones_only_waveform_dependent_shape_without_mutating_model():
    from onnx import numpy_helper
    model = toy_model()
    original = model.SerializeToString()
    derived, audit = transform_batch(model, 2, sample_count=4, embedding_size=4)
    assert original == model.SerializeToString()
    assert derived.graph.node[1].input[1] == 'shared_shape'
    assert derived.graph.node[0].input[1] != 'shared_shape'
    originals = {item.name: item.SerializeToString() for item in model.graph.initializer}
    modified = {item.name: item.SerializeToString() for item in derived.graph.initializer}
    assert all(modified[name] == data for name, data in originals.items())
    shape = next(item for item in derived.graph.initializer if item.name == derived.graph.node[0].input[1])
    np.testing.assert_array_equal(numpy_helper.to_array(shape), [2, 4])
    assert audit['changed_shape_nodes'] == 1


def test_transformed_toy_preserves_row_semantics():
    import onnxruntime as ort
    derived, _ = transform_batch(toy_model(), 4, sample_count=4, embedding_size=4)
    values = np.arange(16, dtype=np.float32).reshape(4, 4)
    actual = ort.InferenceSession(derived.SerializeToString(), providers=['CPUExecutionProvider']).run(None, {'waveform': values})[0]
    np.testing.assert_array_equal(actual, values + np.arange(4, dtype=np.float32))


@pytest.mark.parametrize('batch', [0, 1, 3, 16, True])
def test_rejects_unsupported_batch(batch):
    with pytest.raises(ValueError, match='batch'):
        transform_batch(toy_model(), batch, sample_count=4, embedding_size=4)


def test_rejects_dynamic_shape_target():
    model = toy_model()
    model.graph.node[0].input[1] = 'dynamic'
    with pytest.raises(ValueError, match='shape'):
        transform_batch(model, 2, sample_count=4, embedding_size=4)


def test_detects_signed_zero_and_nonfinite_not_only_allclose():
    reference = np.array([[0., 1.]], np.float32)
    changed = reference.copy()
    changed[0, 0] = -0.
    assert compare_vectors(reference, changed)['changed_elements'] == 1
    assert not compare_vectors(reference, changed)['raw_bit_exact']
    changed[0, 1] = np.nan
    assert not compare_vectors(reference, changed)['finite']


def test_rejects_wrong_vector_shape_and_dtype():
    reference = np.zeros((2, 4), np.float32)
    with pytest.raises(ValueError):
        compare_vectors(reference, reference.astype(np.float64))
    with pytest.raises(ValueError):
        compare_vectors(reference, reference[:1])


def test_profile_aggregates_only_provider_node_events_and_labels_scope():
    events = [{'cat': 'Node', 'dur': 20, 'args': {'provider': 'CUDAExecutionProvider', 'op_name': 'Conv'}},
              {'cat': 'Node', 'dur': 3, 'args': {'provider': 'CPUExecutionProvider', 'op_name': 'Add'}},
              {'cat': 'Session', 'dur': 100, 'args': {}},
              {'cat': 'Node', 'dur': 10, 'args': {'op_name': 'Memcpy'}}]
    result = profile_summary(events)
    assert result['providers']['CUDAExecutionProvider']['microseconds'] == 20
    assert result['providers']['CPUExecutionProvider']['events'] == 1
    assert 'not exclusive GPU' in result['scope']


def test_preserves_original_weighted_matmul_row_shapes():
    import onnxruntime as ort
    from onnx import helper, numpy_helper, TensorProto
    weight = numpy_helper.from_array(np.arange(16, dtype=np.float32).reshape(4, 4), 'weight')
    graph = helper.make_graph([helper.make_node('MatMul', ['waveform', 'weight'], ['audio_embedding'], name='linear')],
                              'matmul', [helper.make_tensor_value_info('waveform', TensorProto.FLOAT, [2, 4])],
                              [helper.make_tensor_value_info('audio_embedding', TensorProto.FLOAT, [2, 4])], [weight])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 20)], ir_version=10)
    original = model.SerializeToString()
    derived, audit = preserve_weighted_matmul_shapes(model, 2)
    assert model.SerializeToString() == original
    assert audit['split_weighted_matrix_nodes'] == 1
    assert [node.op_type for node in derived.graph.node] == ['Split', 'MatMul', 'MatMul', 'Concat']
    assert derived.graph.initializer[0].SerializeToString() == weight.SerializeToString()
    values = np.arange(8, dtype=np.float32).reshape(2, 4)
    actual = ort.InferenceSession(derived.SerializeToString(), providers=['CPUExecutionProvider']).run(None, {'waveform': values})[0]
    np.testing.assert_array_equal(actual, values @ np.arange(16, dtype=np.float32).reshape(4, 4))


def test_restores_missing_original_initializers_and_rejects_changed_values():
    import copy
    from onnx import numpy_helper
    original = toy_model()
    optimized = copy.deepcopy(original)
    del optimized.graph.initializer[0]
    restored = restore_original_initializers(optimized, original)
    assert {value.name: value.SerializeToString() for value in restored.graph.initializer} == {value.name: value.SerializeToString() for value in original.graph.initializer}
    optimized.graph.initializer[0].CopyFrom(numpy_helper.from_array(np.ones((1, 4), np.float32), 'weight'))
    with pytest.raises(ValueError, match='values changed'):
        restore_original_initializers(optimized, original)


def test_rebinds_single_batch_bias_softmax_outer_broadcast():
    from onnx import helper, numpy_helper, TensorProto
    bias = numpy_helper.from_array(np.zeros((1, 4), np.float32), 'bias')
    node = helper.make_node('BiasSoftmax', ['waveform', 'bias'], ['audio_embedding'], domain='com.microsoft', axis=1, is_inner_broadcast=1)
    graph = helper.make_graph([node], 'bias', [helper.make_tensor_value_info('waveform', TensorProto.FLOAT, [1, 4])],
                              [helper.make_tensor_value_info('audio_embedding', TensorProto.FLOAT, [1, 4])], [bias])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 20), helper.make_opsetid('com.microsoft', 1)], ir_version=10)
    derived, audit = transform_batch(model, 2, sample_count=4, embedding_size=4)
    assert next(attr.i for attr in derived.graph.node[0].attribute if attr.name == 'is_inner_broadcast') == 0
    assert next(attr.i for attr in model.graph.node[0].attribute if attr.name == 'is_inner_broadcast') == 1
    assert audit['changed_bias_broadcasts'] == 1


def test_can_isolate_both_attention_matrix_inputs():
    import onnxruntime as ort
    from onnx import helper, TensorProto
    graph = helper.make_graph([helper.make_node('MatMul', ['waveform', 'waveform'], ['audio_embedding'], name='attention')],
                              'attention', [helper.make_tensor_value_info('waveform', TensorProto.FLOAT, [2, 2, 2])],
                              [helper.make_tensor_value_info('audio_embedding', TensorProto.FLOAT, [2, 2, 2])])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 20)], ir_version=10)
    derived, audit = preserve_weighted_matmul_shapes(model, 2, split_attention=True)
    assert audit['split_attention_nodes'] == 1
    values = np.arange(8, dtype=np.float32).reshape(2, 2, 2)
    actual = ort.InferenceSession(derived.SerializeToString(), providers=['CPUExecutionProvider']).run(None, {'waveform': values})[0]
    np.testing.assert_array_equal(actual, values @ values)

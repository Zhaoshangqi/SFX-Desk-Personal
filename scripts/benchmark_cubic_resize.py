import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np


def cubic_table(input_height, output_height):
    coordinates = np.arange(output_height, dtype=np.float32) * np.float32(input_height - 1) / np.float32(output_height - 1)
    base = np.floor(coordinates).astype(np.int64)
    fraction = coordinates - base.astype(np.float32)
    coefficient = np.float32(-.75)
    plus = fraction + np.float32(1)
    minus = np.float32(1) - fraction
    far = np.float32(2) - fraction
    first = ((coefficient * plus - np.float32(5) * coefficient) * plus + np.float32(8) * coefficient) * plus - np.float32(4) * coefficient
    second = ((coefficient + np.float32(2)) * fraction - (coefficient + np.float32(3))) * fraction * fraction + np.float32(1)
    third = ((coefficient + np.float32(2)) * minus - (coefficient + np.float32(3))) * minus * minus + np.float32(1)
    fourth = ((coefficient * far - np.float32(5) * coefficient) * far + np.float32(8) * coefficient) * far - np.float32(4) * coefficient
    indices = np.clip(base[None, :] + np.arange(-1, 3, dtype=np.int64)[:, None], 0, input_height - 1)
    return indices, np.stack((first, second, third, fourth))


def resize_rows(values, indices, coefficients):
    output = np.zeros((*values.shape[:2], indices.shape[1], values.shape[3]), dtype=np.float32)
    for position in range(4):
        output += values[:, :, indices[position], :] * coefficients[position][None, None, :, None]
    return output


def reflect_indices(length, padding):
    return np.pad(np.arange(length, dtype=np.int64), (padding, padding), mode='reflect')


def prepare(source, destination, gpu_pad=False):
    import onnx
    from onnx import helper, numpy_helper, TensorProto
    signature = hashlib.sha256(source.read_bytes()).hexdigest()
    model = onnx.load(source)
    resize = [node for node in model.graph.node if node.op_type == 'Resize']
    assert len(resize) == 1
    node = resize[0]
    shape_info = next(value for value in model.graph.value_info if value.name == node.input[0])
    assert [dimension.dim_value for dimension in shape_info.type.tensor_type.shape.dim] == [1, 1, 1001, 64]
    attributes = {item.name: helper.get_attribute_value(item) for item in node.attribute}
    assert attributes['mode'] == b'cubic' and attributes['coordinate_transformation_mode'] == b'align_corners'
    assert attributes['antialias'] == 0 and attributes['exclude_outside'] == 0 and attributes['cubic_coeff_a'] == -.75
    size_tensor = next(initial for initial in model.graph.initializer if initial.name == node.input[3])
    np.testing.assert_array_equal(numpy_helper.to_array(size_tensor), [1, 1, 1024, 64])
    indices, coefficients = cubic_table(1001, 1024)
    replacements = [
        helper.make_node('Abs', [node.input[0]], ['probe_cubic_abs'], name='probe_cubic_abs'),
        helper.make_node('LessOrEqual', ['probe_cubic_abs', 'probe_cubic_zero'], ['probe_cubic_is_zero'], name='probe_cubic_equal'),
        helper.make_node('Where', ['probe_cubic_is_zero', 'probe_cubic_zero', node.input[0]], ['probe_cubic_input'], name='probe_cubic_zero_sign'),
    ]
    constants = [numpy_helper.from_array(np.array(0, dtype=np.float32), 'probe_cubic_zero')]
    accumulated = 'probe_cubic_zero'
    for position in range(4):
        prefix = f'probe_cubic_{position}'
        constants.extend([numpy_helper.from_array(indices[position], prefix + '_indices'), numpy_helper.from_array(coefficients[position][None, None, :, None], prefix + '_weights')])
        replacements.extend([
            helper.make_node('Gather', ['probe_cubic_input', prefix + '_indices'], [prefix + '_rows'], axis=2, name=prefix + '_gather'),
            helper.make_node('Mul', [prefix + '_rows', prefix + '_weights'], [prefix + '_weighted'], name=prefix + '_mul'),
            helper.make_node('Add', [accumulated, prefix + '_weighted'], [node.output[0] if position == 3 else prefix + '_sum'], name=prefix + '_add'),
        ])
        accumulated = replacements[-1].output[0]
    original_nodes = list(model.graph.node)
    pad_replacement = None
    if gpu_pad:
        pads = [original for original in original_nodes if original.op_type == 'Pad']
        assert len(pads) == 1
        pad = pads[0]
        pad_shape = next(value for value in model.graph.value_info if value.name == pad.input[0])
        assert [dimension.dim_value for dimension in pad_shape.type.tensor_type.shape.dim] == [1, 1, 480000]
        assert helper.get_attribute_value(next(item for item in pad.attribute if item.name == 'mode')) == b'reflect'
        pad_sizes = next(initial for initial in model.graph.initializer if initial.name == pad.input[1])
        np.testing.assert_array_equal(numpy_helper.to_array(pad_sizes), [0, 0, 512, 0, 0, 512])
        constants.append(numpy_helper.from_array(reflect_indices(480000, 512), 'probe_pad_indices'))
        pad_replacement = helper.make_node('Gather', [pad.input[0], 'probe_pad_indices'], list(pad.output), axis=2, name='probe_pad_gather')
    del model.graph.node[:]
    for original in original_nodes:
        if original.name == node.name:
            model.graph.node.extend(replacements)
        elif gpu_pad and original.name == pad.name:
            model.graph.node.append(pad_replacement)
        else:
            model.graph.node.append(original)
    model.graph.initializer.extend(constants)
    onnx.checker.check_model(model)
    destination.mkdir(parents=True, exist_ok=False)
    onnx.save(model, destination / 'audio-cubic-gather.onnx')
    input_info = helper.make_tensor_value_info(node.input[0], TensorProto.FLOAT, [1, 1, 1001, 64])
    output_info = helper.make_tensor_value_info(node.output[0], TensorProto.FLOAT, [1, 1, 1024, 64])
    for name, nodes, initializers in [('native', [node], [size_tensor]), ('gather', replacements, constants)]:
        probe_initializers = [initial for initial in initializers if initial.name != 'probe_pad_indices']
        probe = helper.make_model(helper.make_graph(nodes, name, [input_info], [output_info], probe_initializers), opset_imports=[helper.make_opsetid('', 20)], ir_version=10)
        onnx.checker.check_model(probe)
        onnx.save(probe, destination / (name + '.onnx'))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == signature
    report = dict(scope='Isolated derived graph only; original model unchanged; acceptance requires operator and full vector bit parity', original_sha256=signature, source=str(source), attributes={key: value.decode() if isinstance(value, bytes) else value for key, value in attributes.items()}, input_shape=[1, 1, 1001, 64], output_shape=[1, 1, 1024, 64])
    report['pad_replaced'] = gpu_pad
    (destination / 'preparation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('PROBE=' + str(destination.resolve()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=Path('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models/onnx/quantized/clap_audio_encoder_f32.onnx'))
    parser.add_argument('--destination', type=Path, default=Path('.cache') / ('cubic-probe-' + str(time.time_ns())))
    parser.add_argument('--gpu-pad', action='store_true')
    options = parser.parse_args()
    prepare(options.source, options.destination, options.gpu_pad)

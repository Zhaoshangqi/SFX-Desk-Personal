import argparse
from collections import defaultdict
import copy
import gc
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import numpy as np


PRODUCTION = Path('F:/SFX-Desk-Personal')
ORIGINAL = PRODUCTION / 'app-library-controls-v31/resources/models/onnx/quantized/clap_audio_encoder_f32.onnx'
FAST_ROOT = PRODUCTION / 'app-library-controls-v31/resources/worker/_internal/sfx_model_kit/fast-audio'
SOURCE = Path('F:/SFX-Scan-Isolated-QA/local-audio-1790734927973304700/audio')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def transform_batch(model, batch, sample_count=480000, embedding_size=512):
    import onnx
    from onnx import numpy_helper
    if type(batch) is not int or batch not in (2, 4):
        raise ValueError('Unsupported batch; only 2/4 are research candidates')
    if len(model.graph.input) != 1 or len(model.graph.output) != 1:
        raise ValueError('Unexpected model inputs/outputs')
    expected_shapes = ([1, sample_count], [1, embedding_size])
    for value, expected in zip([model.graph.input[0], model.graph.output[0]], expected_shapes):
        if [dim.dim_value for dim in value.type.tensor_type.shape.dim] != expected:
            raise ValueError('Unexpected fixed input/output shape')
    derived = copy.deepcopy(model)
    constants = {value.name: numpy_helper.to_array(value) for value in model.graph.initializer}
    occupied = {value.name for value in model.graph.initializer}
    dependent = {derived.graph.input[0].name}
    changes = []
    bias_changes = 0
    for position, node in enumerate(derived.graph.node):
        tainted = any(name in dependent for name in node.input)
        if not tainted:
            continue
        dependent.update(node.output)
        if node.op_type == 'BiasSoftmax':
            inner = next((attribute for attribute in node.attribute if attribute.name == 'is_inner_broadcast'), None)
            if inner is not None and inner.i == 1:
                bias = constants.get(node.input[1])
                if bias is None or bias.ndim < 2 or bias.shape[0] != 1:
                    raise ValueError('Unsupported fused bias broadcast')
                inner.i = 0
                bias_changes += 1
        if node.op_type not in ('Reshape', 'Expand'):
            continue
        if len(node.input) < 2 or node.input[1] not in constants:
            raise ValueError('Nonconstant shape target is unsupported')
        target = constants[node.input[1]]
        if target.dtype != np.int64 or target.ndim != 1 or not target.size or np.any(target == 0):
            raise ValueError('Unexpected shape target')
        if target[0] == -1 and node.op_type == 'Reshape':
            continue
        if target[0] < 1:
            raise ValueError('Unsupported leading shape dimension')
        changed = target.copy()
        changed[0] *= batch
        name = f'batch_pilot_shape_{position}'
        if name in occupied:
            raise ValueError('Shape initializer name collision')
        occupied.add(name)
        derived.graph.initializer.append(numpy_helper.from_array(changed, name))
        changes.append({'node': node.name, 'operator': node.op_type, 'original_target': target.tolist(), 'batch_target': changed.tolist()})
        node.input[1] = name
    for value in [derived.graph.input[0], derived.graph.output[0]]:
        value.type.tensor_type.shape.dim[0].dim_value = batch
    del derived.graph.value_info[:]
    derived = onnx.shape_inference.infer_shapes(derived, strict_mode=True)
    onnx.checker.check_model(derived)
    original_weights = {value.name: value.SerializeToString() for value in model.graph.initializer}
    actual_weights = {value.name: value.SerializeToString() for value in derived.graph.initializer}
    if any(actual_weights.get(name) != content for name, content in original_weights.items()):
        raise ValueError('Original initializer changed')
    return derived, {'batch': batch, 'changed_shape_nodes': len(changes), 'changed_bias_broadcasts': bias_changes, 'changes': changes,
                     'original_initializers_byte_identical': True, 'original_initializer_count': len(original_weights)}


def preserve_weighted_matmul_shapes(model, batch, split_attention=False, split_convolutions=False):
    import onnx
    from onnx import helper
    if type(batch) is not int or batch not in (2, 4):
        raise ValueError('Unsupported batch')
    derived = copy.deepcopy(model)
    initializers = {value.name for value in derived.graph.initializer}
    dependent = {derived.graph.input[0].name}
    nodes = []
    count = 0
    attention_count = 0
    convolution_count = 0
    for position, node in enumerate(derived.graph.node):
        tainted = any(name in dependent for name in node.input)
        if tainted:
            dependent.update(node.output)
        matrix = node.op_type in ('MatMul', 'Gemm', 'FusedMatMul')
        weighted = matrix and node.input[1] in initializers
        attention = matrix and split_attention and node.input[1] in dependent and not weighted
        convolution = split_convolutions and node.op_type == 'Conv'
        if not tainted or not (weighted or attention or convolution):
            nodes.append(node)
            continue
        prefix = f'batch_pilot_matrix_{position}'
        inputs = [f'{prefix}_input_{index}' for index in range(batch)]
        outputs = [f'{prefix}_output_{index}' for index in range(batch)]
        nodes.append(helper.make_node('Split', [node.input[0]], inputs, axis=0, num_outputs=batch, name=prefix + '_split'))
        right_inputs = None
        if attention:
            right_inputs = [f'{prefix}_right_{index}' for index in range(batch)]
            nodes.append(helper.make_node('Split', [node.input[1]], right_inputs, axis=0, num_outputs=batch, name=prefix + '_split_right'))
        for index in range(batch):
            single = copy.deepcopy(node)
            single.name = f'{prefix}_single_{index}'
            single.input[0] = inputs[index]
            if right_inputs:
                single.input[1] = right_inputs[index]
            single.output[0] = outputs[index]
            nodes.append(single)
        nodes.append(helper.make_node('Concat', outputs, list(node.output), axis=0, name=prefix + '_concat'))
        count += int(weighted)
        attention_count += int(attention)
        convolution_count += int(convolution)
    del derived.graph.node[:]
    derived.graph.node.extend(nodes)
    del derived.graph.value_info[:]
    derived = onnx.shape_inference.infer_shapes(derived, strict_mode=True)
    onnx.checker.check_model(derived)
    return derived, {'split_weighted_matrix_nodes': count, 'split_attention_nodes': attention_count,
                     'split_convolution_nodes': convolution_count, 'scope': 'Hybrid batch with independent original-shape reductions; parity still required'}


def restore_original_initializers(optimized, original):
    from onnx import numpy_helper
    derived = copy.deepcopy(optimized)
    originals = {value.name: value for value in original.graph.initializer}
    present = set()
    for value in derived.graph.initializer:
        present.add(value.name)
        if value.name not in originals:
            continue
        expected = numpy_helper.to_array(originals[value.name])
        actual = numpy_helper.to_array(value)
        if expected.shape != actual.shape or expected.dtype != actual.dtype or expected.tobytes() != actual.tobytes():
            raise ValueError('Original initializer values changed in optimized graph')
        value.CopyFrom(originals[value.name])
    derived.graph.initializer.extend(copy.deepcopy(value) for name, value in originals.items() if name not in present)
    return derived


def compare_vectors(reference, actual):
    if reference.shape != actual.shape or reference.ndim != 2 or reference.dtype != np.float32 or actual.dtype != np.float32:
        raise ValueError('Expected equal-shaped float32 vector matrices')
    different = reference.view('u4') != actual.view('u4')
    finite = bool(np.isfinite(actual).all() and np.isfinite(reference).all())
    return {'finite': finite, 'raw_bit_exact': finite and not bool(different.any()),
            'changed_elements': int(different.sum()), 'changed_rows': int(different.any(axis=1).sum()),
            'max_abs_error': float(np.max(np.abs(reference - actual))) if finite else None}


def profile_summary(events):
    providers = defaultdict(lambda: {'events': 0, 'microseconds': 0, 'operators': defaultdict(int)})
    for event in events:
        provider = event.get('args', {}).get('provider')
        if event.get('cat') != 'Node' or not provider:
            continue
        entry = providers[provider]
        entry['events'] += 1
        entry['microseconds'] += event.get('dur', 0)
        entry['operators'][event['args'].get('op_name', '')] += event.get('dur', 0)
    return {'scope': 'ORT node execution/launch intervals, not exclusive GPU kernel time or additive ingestion stage time',
            'providers': dict(providers)}


def ensure_idle():
    database = PRODUCTION / 'data/app.sqlite3'
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
        if connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling')").fetchone():
            raise RuntimeError('Active formal scan; refusing GPU experiment')


def prepare(root, preserve_matrices=False, optimized_base=None, preserve_all_reductions=False):
    import onnx
    manifest = json.loads((FAST_ROOT / 'manifest.json').read_text(encoding='utf-8'))
    original_hash, fast_hash = digest(ORIGINAL), digest(FAST_ROOT / 'audio.onnx')
    if original_hash != manifest['source_sha256'] or fast_hash != manifest['artifact_sha256']:
        raise ValueError('Accepted graph/source binding mismatch')
    root.mkdir(parents=True, exist_ok=False)
    model = onnx.load(FAST_ROOT / 'audio.onnx')
    if optimized_base is not None:
        model = restore_original_initializers(onnx.load(optimized_base), model)
    audits = []
    for batch in (2, 4):
        candidate, audit = transform_batch(model, batch)
        if preserve_matrices:
            candidate, matrix_audit = preserve_weighted_matmul_shapes(candidate, batch, preserve_all_reductions, preserve_all_reductions)
            audit.update(matrix_audit)
        destination = root / f'audio-batch{batch}.onnx'
        onnx.save(candidate, destination)
        audit['sha256'] = digest(destination)
        audits.append(audit)
    report = {'scope': 'Isolated fixed-batch graph experiment; no production integration',
              'original': str(ORIGINAL), 'original_sha256': original_hash,
              'accepted': str(FAST_ROOT / 'audio.onnx'), 'accepted_sha256': fast_hash,
              'runtime': manifest['runtime'], 'audits': audits,
              'optimized_base': str(optimized_base) if optimized_base else None,
              'optimized_base_sha256': digest(optimized_base) if optimized_base else None}
    (root / 'preparation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'root': str(root), 'shape_changes': [audit['changed_shape_nodes'] for audit in audits]}), flush=True)


def verify(root, source, file_count):
    import onnxruntime as ort
    from sfx_model_kit.audio import iter_model_windows, load_audio_mono
    from sfx_model_kit.gpu_components import prepare_audio_gpu
    ensure_idle()
    preparation = json.loads((root / 'preparation.json').read_text(encoding='utf-8'))
    if ort.__version__ != preparation['runtime']:
        raise ValueError('Runtime differs from accepted graph binding')
    for kind in ('original', 'accepted'):
        if digest(preparation[kind]) != preparation[kind + '_sha256']:
            raise ValueError('Model hash changed')
    for audit in preparation['audits']:
        if digest(root / f"audio-batch{audit['batch']}.onnx") != audit['sha256']:
            raise ValueError('Candidate hash changed')
    prepare_audio_gpu(['CUDAExecutionProvider'])
    files = sorted(source.glob('*.wav'))[:file_count]
    if len(files) != file_count or file_count < 1:
        raise ValueError('Not enough real source files')
    signatures = [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    generator = np.random.default_rng(20261009)
    impulse = np.zeros(480000, np.float32)
    impulse[[0, 512, 479999]] = [.2, -.2, .1]
    windows = [np.zeros(480000, np.float32), generator.uniform(-.2, .2, 480000).astype(np.float32), impulse,
               np.full(480000, -0., np.float32)]
    labels = ['zero', 'random', 'impulse', 'negative_zero']
    for path in files:
        waveform, rate = load_audio_mono(path)
        for start, end, window in iter_model_windows(waveform, rate):
            windows.append(window)
            labels.append(f'{path.name}:{start}:{end}')
    real_window_count = len(windows) - 4
    padding = (-len(windows)) % 4
    windows.extend(windows[:padding])
    labels.extend(labels[:padding])
    inputs = np.ascontiguousarray(windows, dtype=np.float32)

    def session(path, profile=False):
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.log_severity_level = 3
        settings.enable_profiling = profile
        settings.profile_file_prefix = str(root / 'accepted-profile')
        engine = ort.InferenceSession(str(path), sess_options=settings,
                                      providers=['CUDAExecutionProvider', 'CPUExecutionProvider'],
                                      provider_options=[{'use_tf32': '0'}, {}])
        if 'CUDAExecutionProvider' not in engine.get_providers():
            raise RuntimeError('CUDA provider not active')
        return engine

    def infer(engine, batch, values):
        return np.concatenate([engine.run(['audio_embedding'], {'waveform': values[position:position + batch]})[0]
                               for position in range(0, len(values), batch)])

    report = {'scope': 'Isolated warm model inference with host transfers; not complete ingestion or native UI acceptance',
              'runtime': ort.__version__, 'real_files': len(files), 'real_windows': real_window_count,
              'synthetic_windows': 4, 'padding_windows': padding, 'timed_windows': len(inputs), 'candidates': []}
    original = session(preparation['original'])
    expected = infer(original, 1, inputs)
    del original
    gc.collect()
    accepted = session(preparation['accepted'])
    reference = infer(accepted, 1, inputs)
    report['accepted_vs_original'] = compare_vectors(expected, reference)
    if not report['accepted_vs_original']['raw_bit_exact']:
        raise ValueError('Accepted single-window baseline failed parity')
    for batch in (2, 4):
        ensure_idle()
        started = time.perf_counter()
        candidate = session(root / f'audio-batch{batch}.onnx')
        load_seconds = time.perf_counter() - started
        actual = infer(candidate, batch, inputs)
        reversed_actual = infer(candidate, batch, np.ascontiguousarray(inputs[::-1]))[::-1].copy()
        comparisons = compare_vectors(reference, actual), compare_vectors(reference, reversed_actual)
        result = {'batch': batch, 'load_seconds': load_seconds, 'normal': comparisons[0], 'reversed': comparisons[1],
                  'accepted': all(item['raw_bit_exact'] for item in comparisons), 'timings': []}
        for mode, engine, size in [('single', accepted, 1), ('batch', candidate, batch), ('batch', candidate, batch), ('single', accepted, 1)]:
            ensure_idle()
            started = time.perf_counter()
            for repeat in range(3):
                timed = infer(engine, size, inputs)
            elapsed = time.perf_counter() - started
            np.testing.assert_array_equal(timed.view('u4'), (reference if size == 1 else actual).view('u4'))
            result['timings'].append({'mode': mode, 'seconds': elapsed, 'windows': len(inputs) * 3})
        baseline_mean = np.mean([item['seconds'] for item in result['timings'] if item['mode'] == 'single'])
        candidate_mean = np.mean([item['seconds'] for item in result['timings'] if item['mode'] == 'batch'])
        result['elapsed_reduction_percent_diagnostic_only'] = float((1 - candidate_mean / baseline_mean) * 100)
        report['candidates'].append(result)
        (root / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(result), flush=True)
        del candidate, engine
        gc.collect()
    del accepted
    gc.collect()
    profiled = session(preparation['accepted'], True)
    infer(profiled, 1, inputs[:4])
    trace = Path(profiled.end_profiling())
    report['accepted_profile'] = profile_summary(json.loads(trace.read_text(encoding='utf-8')))
    report['accepted_profile']['path'] = str(trace)
    report['source_signatures_unchanged'] = signatures == [(str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in files]
    report['models_unchanged'] = all(digest(preparation[kind]) == preparation[kind + '_sha256'] for kind in ('original', 'accepted'))
    if not report['source_signatures_unchanged'] or not report['models_unchanged']:
        raise ValueError('Source or model changed during experiment')
    (root / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(root / 'verification.json'), 'profile': report['accepted_profile'],
                      'source_signatures_unchanged': True, 'models_unchanged': True}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('prepare', 'verify'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--files', type=int, default=10)
    parser.add_argument('--preserve-matrix-shapes', action='store_true')
    parser.add_argument('--optimized-base', type=Path)
    parser.add_argument('--preserve-all-reductions', action='store_true')
    options = parser.parse_args()
    if options.command == 'prepare':
        prepare(options.root, options.preserve_matrix_shapes, options.optimized_base, options.preserve_all_reductions)
    else:
        verify(options.root, options.source, options.files)

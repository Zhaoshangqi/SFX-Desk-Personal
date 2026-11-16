import argparse
import hashlib
import json
from pathlib import Path

import onnxruntime as ort

from sfx_model_kit.prepared_sessions import binding


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    arguments = parser.parse_args()
    boundary = Path(__file__).resolve().parents[1] / 'portable-candidates'
    source_root, target_root = arguments.source.resolve(), arguments.target.resolve()
    if source_root == target_root or not all(path.is_relative_to(boundary) for path in (source_root, target_root)):
        raise ValueError('Only distinct isolated candidate model roots are permitted')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    for relative in ('translation/encoder.onnx', 'translation/decoder.onnx', 'onnx/quantized/clap_text_encoder_f16.onnx'):
        source, target = source_root / relative, target_root / relative
        artifact = source.with_suffix('.prepared.ort')
        copied = target.with_suffix('.prepared.ort')
        expected = json.loads(source.with_suffix('.prepared.json').read_text(encoding='utf8'))
        if expected != binding(source, artifact, options):
            raise ValueError('Source prepared binding is no longer valid')
        if digest(source) != digest(target) or digest(artifact) != digest(copied):
            raise ValueError('Copied model bytes differ')
        if expected != binding(source, artifact, options):
            raise ValueError('Source changed during verification')
        with target.with_suffix('.prepared.json').open('x', encoding='utf8') as stream:
            json.dump(binding(target, copied, options), stream)
        print('Verified copied original and prepared model:', relative, flush=True)


if __name__ == '__main__':
    main()

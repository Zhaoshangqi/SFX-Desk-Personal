import argparse
import gc
import json
from pathlib import Path
import time

import onnxruntime as ort

from sfx_model_kit.prepared_sessions import binding


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('models', type=Path)
    arguments = parser.parse_args()
    root = arguments.models.resolve()
    project = Path(__file__).resolve().parents[1]
    if not root.is_relative_to(project / 'portable-candidates'):
        raise ValueError('Prepare only an isolated candidate model directory')
    for relative in ('translation/encoder.onnx', 'translation/decoder.onnx', 'onnx/quantized/clap_text_encoder_f16.onnx'):
        source = root / relative
        target = source.with_suffix('.prepared.ort')
        manifest = source.with_suffix('.prepared.json')
        if target.exists() or manifest.exists():
            raise ValueError('Refusing to overwrite prepared graph')
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 4
        options.optimized_model_filepath = str(target)
        started = time.perf_counter()
        session = ort.InferenceSession(str(source), options, providers=['CPUExecutionProvider'])
        del session
        gc.collect()
        manifest.write_text(json.dumps(binding(source, target, options)), encoding='utf8')
        print(json.dumps(dict(model=relative, prepareMs=(time.perf_counter()-started)*1000)), flush=True)


if __name__ == '__main__':
    main()

import gc
import argparse
import hashlib
import json
from pathlib import Path
import time
import uuid

import onnxruntime as ort

from sfx_model_kit.runtime import ClapRuntime
from sfx_model_kit.translation import LocalTranslator


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--format', choices=('onnx', 'ort'), default='onnx')
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    models = root / 'portable-candidates/startup-policy-20260923-v23/SFX Desk Personal/resources/models'
    output = root / '.cache' / ('session-probe-' + uuid.uuid4().hex[:8])
    output.mkdir()
    original = ort.InferenceSession
    report = dict(boundary='Isolated CPU optimization experiment, not enabled in production.', format=arguments.format, modes={})
    try:
        for mode in ('source', 'optimized'):
            timings, digests = {}, []

            class Observed:
                def __init__(self, session):
                    self.session = session

                def __getattr__(self, name):
                    return getattr(self.session, name)

                def run(self, *args, **kwargs):
                    result = self.session.run(*args, **kwargs)
                    digests.append([hashlib.sha256(value.tobytes()).hexdigest() for value in result])
                    return result

            def create(path, sess_options=None, providers=None, **kwargs):
                target = output / (Path(path).stem + '.' + arguments.format)
                options = sess_options or ort.SessionOptions()
                if mode == 'source':
                    options.optimized_model_filepath = str(target)
                else:
                    path = str(target)
                    options.optimized_model_filepath = ''
                    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
                started = time.perf_counter()
                session = original(path, sess_options=options, providers=providers, **kwargs)
                timings[Path(path).name] = (time.perf_counter() - started) * 1000
                return Observed(session)

            ort.InferenceSession = create
            translator = LocalTranslator(models)
            translations = [translator.translate(query) for query in ('森林里的鸟叫', '金属碰撞', '雨滴打在屋顶上')]
            del translator
            gc.collect()
            runtime = ClapRuntime(models, intra_op_threads=4)
            vectors = [hashlib.sha256(runtime.embed_text(query).tobytes()).hexdigest()
                       for query in ('armor', 'bow and arrow', 'sword', 'glass breaking', 'sound effect')]
            del runtime
            gc.collect()
            report['modes'][mode] = dict(timings=timings, translations=translations, vectors=vectors, outputs=digests)
            (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        before, after = report['modes']['source'], report['modes']['optimized']
        report['bitwiseEqual'] = all(before[key] == after[key] for key in ('translations', 'vectors', 'outputs'))
        (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    finally:
        ort.InferenceSession = original
    print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

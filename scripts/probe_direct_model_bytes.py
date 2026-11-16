import gc
import faulthandler
import argparse
import hashlib
import json
from pathlib import Path
import time
import uuid

import onnxruntime as ort

from sfx_model_kit.runtime import ClapRuntime
from sfx_model_kit.translation import LocalTranslator
from measure_fast_search import QUERIES


parser = argparse.ArgumentParser()
parser.add_argument('--variant', choices=('no-prepack', 'bytes', 'native', 'owned'), default='no-prepack')
arguments = parser.parse_args()
root = Path(__file__).resolve().parents[1]
models = root / 'portable-candidates/prepared-cold-20260923-v25/SFX Desk Personal/resources/models'
output = root / '.cache' / ('direct-bytes-' + uuid.uuid4().hex[:8])
output.mkdir()
original = ort.InferenceSession
faulthandler.enable()
report = dict(boundary='Experimental prepared-file versus owned-byte-buffer load; no production enablement.', modes={})
try:
    for mode in ('file', arguments.variant):
        print('Starting', mode, flush=True)
        timings, outputs = {}, []
        class Observed:
            def __init__(self, session):
                self.session = session
            def __getattr__(self, name):
                return getattr(self.session, name)
            def run(self, *args, **kwargs):
                values = self.session.run(*args, **kwargs)
                outputs.append([hashlib.sha256(value.tobytes()).hexdigest() for value in values])
                return values
        def create(path, sess_options=None, providers=None, **kwargs):
            name = Path(path).name
            started = time.perf_counter()
            if mode == 'bytes' and name.endswith('.prepared.ort'):
                sess_options.add_session_config_entry('session.use_ort_model_bytes_directly', '1')
                sess_options.add_session_config_entry('session.use_ort_model_bytes_for_initializers', '1')
                path = Path(path).read_bytes()
            if mode == 'no-prepack':
                sess_options.add_session_config_entry('session.disable_prepacking', '1')
            if mode in ('native', 'owned'):
                from sfx_model_kit.native_cpu_session import NativeCpuSession
                session = NativeCpuSession(path, sess_options, mapped=mode == 'owned')
            else:
                session = original(path, sess_options=sess_options, providers=providers, **kwargs)
            timings[name] = (time.perf_counter()-started)*1000
            print(mode, name, timings[name], flush=True)
            return Observed(session)
        ort.InferenceSession = create
        translator = LocalTranslator(models)
        translations = [translator.translate(query) for query in QUERIES]
        runtime = ClapRuntime(models, intra_op_threads=4)
        vectors = [hashlib.sha256(runtime.embed_text(query).tobytes()).hexdigest() for query in translations]
        report['modes'][mode] = dict(timings=timings, translations=translations, vectors=vectors, outputs=outputs)
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        del runtime, translator
        gc.collect()
    report['bitwiseEqual'] = all(report['modes']['file'][key] == report['modes'][arguments.variant][key] for key in ('translations', 'vectors', 'outputs'))
finally:
    ort.InferenceSession = original
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
print(output / 'report.json', flush=True)

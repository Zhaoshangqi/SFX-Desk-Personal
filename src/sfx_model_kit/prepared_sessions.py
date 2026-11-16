import json
import logging
import os
from pathlib import Path
import platform
from concurrent.futures import ThreadPoolExecutor

import onnxruntime as ort

from .restart_cache import file_identity


def native_enabled():
    return (os.environ.get('SFX_NATIVE_CPU_SESSION', '1') == '1'
            and os.name == 'nt' and ort.__version__ == '1.23.2')


def cpu_session_pair(encoder, decoder, options):
    providers = ['CPUExecutionProvider']
    if not native_enabled():
        return cpu_session(encoder, options, providers), cpu_session(decoder, options, providers)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix='translation-model-load') as executor:
        pending = [executor.submit(cpu_session, path, options, providers) for path in (encoder, decoder)]
        try:
            return tuple(future.result() for future in pending)
        except BaseException:
            for future in pending:
                try:
                    session = future.result()
                except BaseException:
                    continue
                close = getattr(session, 'close', None)
                if callable(close):
                    close()
            raise


def binding(source, target, options):
    return dict(version=1, source=file_identity(source), artifact=file_identity(target),
                runtime=ort.__version__, machine=platform.machine(), host=platform.node(),
                processor=platform.processor(), cpu=os.environ.get('PROCESSOR_IDENTIFIER', ''),
                threads=options.intra_op_num_threads, inter_threads=options.inter_op_num_threads,
                execution=int(options.execution_mode), optimization=int(options.graph_optimization_level))


def cpu_session(source, options, providers):
    source = Path(source)
    target = source.with_suffix('.prepared.ort')
    if providers == ['CPUExecutionProvider'] and os.environ.get('SFX_DISABLE_PREPARED_MODELS') != '1':
        try:
            manifest = source.with_suffix('.prepared.json')
            if manifest.stat().st_size > 16384:
                raise ValueError('Oversized prepared model binding')
            expected = json.loads(manifest.read_text(encoding='utf8'))
            if target.is_file() and expected == binding(source, target, options):
                prepared = ort.SessionOptions()
                prepared.intra_op_num_threads = options.intra_op_num_threads
                prepared.inter_op_num_threads = options.inter_op_num_threads
                prepared.execution_mode = options.execution_mode
                prepared.log_severity_level = options.log_severity_level
                prepared.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
                session = None
                if native_enabled():
                    try:
                        from .native_cpu_session import NativeCpuSession
                        session = NativeCpuSession(target, prepared, mapped=os.environ.get('SFX_NATIVE_MAPPED_MODELS', '0') == '1')
                    except Exception:
                        logging.getLogger(__name__).debug('Native CPU loader unavailable; using prepared Python session', exc_info=True)
                if session is None:
                    session = ort.InferenceSession(str(target), sess_options=prepared, providers=providers)
                if expected == binding(source, target, options):
                    return session
        except Exception:
            logging.getLogger(__name__).debug('Prepared model unavailable; using source model', exc_info=True)
    return ort.InferenceSession(str(source), options, providers=providers)

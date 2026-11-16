import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from threading import Lock

import numpy as np
import onnxruntime as ort

from .request_context import checkpoint, RequestCancelled


RECIPE = 'cubic-align-corners-f32-signedzero-reflect-gather-v1'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_dev, stat.st_ino


class VerifiedAudioSession:
    def __init__(self, original, optimized):
        self.original = original
        self.candidate = optimized
        self.optimized = True
        self.lock = Lock()

    def get_providers(self):
        return (self.candidate if self.optimized else self.original).get_providers()

    def run(self, *args, **kwargs):
        if not self.optimized:
            return self.original.run(*args, **kwargs)
        try:
            result = self.candidate.run(*args, **kwargs)
            if not np.isfinite(result[0]).all():
                return self.original.run(*args, **kwargs)
            return result
        except RequestCancelled:
            raise
        except Exception:
            with self.lock:
                if self.optimized:
                    self.optimized = False
                    logging.getLogger(__name__).warning('CLAP fast audio failed; reverted to original graph', exc_info=True)
            return self.original.run(*args, **kwargs)


def audio_session(source, options, providers, factory):
    checkpoint()
    source = Path(source)
    arguments = dict(sess_options=options, providers=providers,
                     provider_options=[{'use_tf32': '0'} if provider == 'CUDAExecutionProvider' else {} for provider in providers])
    original = factory(str(source), **arguments)
    if 'CUDAExecutionProvider' not in providers or os.environ.get('SFX_FAST_AUDIO', '1') != '1':
        return original
    bundled = Path(__file__).with_name('fast-audio')
    root = bundled if getattr(sys, 'frozen', False) else Path(os.environ.get('SFX_FAST_AUDIO_ARTIFACT_ROOT', str(bundled)))
    manifest = root / 'manifest.json'
    if not manifest.is_file():
        return original
    artifact = root / 'audio.onnx'
    checkpoint()
    try:
        if manifest.stat().st_size > 8192:
            raise ValueError('Oversized fast audio manifest')
        binding = json.loads(manifest.read_text(encoding='utf8'))
        if binding.get('version') != 1 or binding.get('recipe') != RECIPE or binding.get('runtime') != ort.__version__:
            raise ValueError('Unsupported fast audio recipe/runtime')
        signatures = identity(source), identity(artifact)
        if binding.get('source_sha256') != digest(source) or binding.get('artifact_sha256') != digest(artifact):
            raise ValueError('Fast audio model binding mismatch')
        candidate = factory(str(artifact), **arguments)
        if 'CUDAExecutionProvider' not in candidate.get_providers():
            raise ValueError('Fast audio requires an active CUDA provider')
    except RequestCancelled:
        raise
    except Exception:
        logging.getLogger(__name__).warning('CLAP fast audio unavailable; using original graph', exc_info=True)
        return original
    generator = np.random.default_rng(20261008)
    windows = [np.zeros((1, 480000), dtype=np.float32), generator.uniform(-.2, .2, (1, 480000)).astype(np.float32)]
    impulse = np.zeros((1, 480000), dtype=np.float32)
    impulse[0, [0, 512, 479999]] = [.2, -.2, .1]
    windows.append(impulse)
    for window in windows:
        checkpoint()
        try:
            expected = original.run(['audio_embedding'], {'waveform': window})[0]
            actual = candidate.run(['audio_embedding'], {'waveform': window})[0]
            if expected.shape != (1, 512) or actual.shape != expected.shape or expected.dtype != np.float32 or actual.dtype != np.float32 or not np.isfinite(actual).all() or not np.array_equal(actual.view('u4'), expected.view('u4')):
                raise ValueError('Fast audio raw-bit self-check failed')
        except RequestCancelled:
            raise
        except Exception:
            logging.getLogger(__name__).warning('CLAP fast audio self-check failed; using original graph', exc_info=True)
            return original
    checkpoint()
    try:
        unchanged = signatures == (identity(source), identity(artifact))
    except OSError:
        unchanged = False
    if not unchanged:
        logging.getLogger(__name__).warning('CLAP fast audio changed during loading; using original graph')
        return original
    logging.getLogger(__name__).warning('CLAP fast audio accepted; source hash bound, float32 raw-bit self-check passed')
    return VerifiedAudioSession(original, candidate)

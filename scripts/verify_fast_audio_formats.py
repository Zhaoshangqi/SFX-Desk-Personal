import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import soundfile as sf

from sfx_model_kit.audio import iter_model_windows, load_audio_mono
from sfx_model_kit.runtime import ClapRuntime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    options.output.mkdir(parents=True, exist_ok=False)
    runtime = ClapRuntime(options.models, providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], intra_op_threads=2)
    session = runtime.audio_session
    assert session.optimized
    with runtime.paths.audio_encoder.open('rb') as stream:
        source_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    generator = np.random.default_rng(20261008)
    results = []
    started = time.perf_counter()
    for rate in (24000, 44100, 48000, 96000, 192000):
        for kind in ('silence', 'impulse', 'stereo-noise'):
            frames = rate * 12 + 1
            samples = np.zeros((frames, 2), np.float32)
            if kind == 'impulse':
                samples[[0, rate, frames - 1]] = [[.2, -.1], [-.2, .1], [.1, -.2]]
            elif kind == 'stereo-noise':
                samples = generator.uniform(-.2, .2, (frames, 2)).astype(np.float32)
            path = options.output / f'{rate}-{kind}.wav'
            sf.write(path, samples, rate, subtype='FLOAT')
            before = path.stat().st_size, path.stat().st_mtime_ns
            waveform, sample_rate = load_audio_mono(path)
            windows = 0
            for start, end, window in iter_model_windows(waveform, sample_rate):
                feed = {'waveform': window[None, :]}
                expected = session.original.run(['audio_embedding'], feed)[0]
                actual = session.run(['audio_embedding'], feed)[0]
                assert session.optimized
                np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))
                windows += 1
            assert before == (path.stat().st_size, path.stat().st_mtime_ns)
            results.append(dict(rate=rate, kind=kind, windows=windows, raw_bit_parity=True))
    with runtime.paths.audio_encoder.open('rb') as stream:
        assert source_hash == hashlib.file_digest(stream, 'sha256').hexdigest()
    report = dict(scope='Integrated CUDA runtime: synthetic stereo float WAV full-window parity, not throughput or UI acceptance', cases=results, source_unchanged=True, seconds=time.perf_counter() - started)
    (options.output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()

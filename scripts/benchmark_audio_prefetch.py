import json
import time
from pathlib import Path

import numpy as np

from sfx_model_kit.runtime import ClapRuntime


def main():
    sample = json.loads(Path('.cache/ten-scan-1790592577325205100/result.json').read_text(encoding='utf-8'))
    paths = [Path(item['path']) for item in sample['files']]
    output = Path('.cache') / ('audio-prefetch-' + str(time.time_ns()) + '.json')
    before = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    runtime = ClapRuntime('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models', intra_op_threads=2)
    started = time.perf_counter()
    runtime.embed_audio(paths[0])
    report = {'scope': 'Same 10 original audio files; full decode and unchanged CLAP inference; excludes metadata, UCS, DB, UI; warm model and filesystem cache', 'warmup_seconds': time.perf_counter() - started, 'providers': runtime.audio_session.get_providers(), 'runs': []}
    assert 'CUDAExecutionProvider' in report['providers']
    expected = None
    for mode in ['serial', 'prefetch', 'prefetch', 'serial']:
        started = time.perf_counter()
        prefetch = runtime.start_audio_prefetch(paths) if mode == 'prefetch' else None
        try:
            vectors = np.concatenate([runtime.embed_audio(path) for path in paths])
        finally:
            if prefetch is not None:
                prefetch.close()
            runtime._audio_prefetch = None
        elapsed = time.perf_counter() - started
        if expected is None:
            expected = vectors
        difference = float(np.max(np.abs(expected - vectors)))
        assert np.array_equal(expected, vectors), difference
        report['runs'].append({'mode': mode, 'seconds': elapsed, 'max_absolute_difference': difference})
        print(json.dumps(report['runs'][-1]), flush=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert before == [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    print('REPORT=' + str(output.resolve()), flush=True)


if __name__ == '__main__':
    main()

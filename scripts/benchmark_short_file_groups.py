import json
from pathlib import Path
import sqlite3
import time

import numpy as np

from sfx_model_kit.audio import iter_model_windows
from sfx_model_kit.desktop_indexer import EXTENSIONS
from sfx_model_kit.runtime import ClapRuntime, normalize_rows


def main():
    production = Path('F:/SFX-Desk-Personal')
    with sqlite3.connect((production / 'data/app.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling') LIMIT 1").fetchone()
    source_report = Path('F:/SFX-Scan-Isolated-QA/window-ingestion-1790666976142933100/report.json')
    source = Path(json.loads(source_report.read_text(encoding='utf-8'))['source'])
    paths = sorted(path for path in source.iterdir() if path.is_file() and path.suffix.lower() in EXTENSIONS)
    signatures = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    output = Path('.cache') / ('short-file-groups-' + str(time.time_ns()) + '.json')
    runtime = ClapRuntime(production / 'app-library-controls-v31/resources/models', intra_op_threads=2, audio_window_workers=4)
    started = time.perf_counter()
    runtime.embed_audio(paths[0])
    assert 'CUDAExecutionProvider' in runtime.audio_session.get_providers()
    report = {'scope': 'Experimental short-file grouping; real decode/preprocessing/inference, warm model; excludes discovery, metadata, UCS, database, UI; not deployed',
              'files': len(paths), 'source': str(source), 'warmupSeconds': time.perf_counter() - started, 'runs': []}
    expected = None
    for mode in ['serial_files', 'group4', 'group4', 'serial_files']:
        started = time.perf_counter()
        prefetch = runtime.start_audio_prefetch(paths)
        rows = []
        try:
            if mode == 'serial_files':
                rows = [runtime.embed_audio(path) for path in paths]
            else:
                for offset in range(0, len(paths), 4):
                    windows = []
                    for path in paths[offset:offset + 4]:
                        waveform, rate = prefetch.take(path)
                        prepared = list(iter_model_windows(waveform, rate))
                        assert len(prepared) == 1, 'Short-file experiment refuses multi-window audio'
                        windows.extend(prepared)
                    vectors, _ = runtime._embed_parallel_windows(iter(windows), 4)
                    rows.extend(normalize_rows(vector) for vector in vectors)
            result = np.concatenate(rows)
        finally:
            prefetch.close()
            runtime._audio_prefetch = None
        elapsed = time.perf_counter() - started
        if expected is None:
            expected = result
        np.testing.assert_array_equal(result, expected)
        report['runs'].append({'mode': mode, 'seconds': elapsed, 'exactParity': True})
        print(json.dumps(report['runs'][-1]), flush=True)
    assert signatures == [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    report['sourceUnchanged'] = True
    output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('REPORT=' + str(output.resolve()), flush=True)


if __name__ == '__main__':
    main()

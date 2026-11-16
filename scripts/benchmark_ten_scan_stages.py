import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from sfx_model_kit import scan_metadata
from sfx_model_kit.audio import load_audio_mono
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.embedded_metadata import extract_metadata
from sfx_model_kit.ucs import UCSModels


def main():
    output = Path('.cache') / ('ten-scan-' + str(time.time_ns()))
    output.mkdir(parents=True)
    source = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
    report = {'scope': 'Workspace code, 10 real files; no vector generation, full-library discovery or UI refresh; OS cache not flushed', 'runs': []}
    vectors = []
    selected = []
    with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        libraries = connection.execute('SELECT id,name FROM libraries ORDER BY id').fetchall()
        for library in libraries:
            candidates = connection.execute('SELECT a.id,a.path,d.duration_ms FROM audio_files a JOIN audio_details d ON d.file_id=a.id WHERE a.library_id=? AND a.available=1 AND d.duration_ms>0 ORDER BY a.id LIMIT 100', (library['id'],)).fetchall()
            for row in candidates:
                generation = connection.execute("SELECT g.matrix_path,v.row_index FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id WHERE v.file_id=? AND g.state='active' LIMIT 1", (row['id'],)).fetchone()
                if generation is None or not Path(row['path']).is_file() or not Path(generation['matrix_path']).is_file():
                    continue
                with Path(generation['matrix_path']).open('rb') as stream:
                    stream.seek(generation['row_index'] * 512 * 4)
                    vector = np.frombuffer(stream.read(512 * 4), dtype=np.float32).copy()
                if vector.shape != (512,):
                    continue
                selected.append(dict(row, library=library['name']))
                vectors.append(vector)
                if len(selected) >= 10 or sum(item['library'] == library['name'] for item in selected) >= 3:
                    break
            if len(selected) >= 10:
                break
    if len(selected) != 10:
        raise RuntimeError(f'Expected ten accessible files, found {len(selected)}')
    report['files'] = selected
    paths = [Path(item['path']) for item in selected]
    before = [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    started = time.perf_counter()
    ucs = UCSModels('F:/SFX-Desk-Personal/app-library-controls-v31/resources/models', providers=['CPUExecutionProvider'])
    report['ucs_initialization_seconds'] = time.perf_counter() - started
    baseline = None
    for mode, workers in [('first_serial', 1), ('warm_serial', 1), ('warm_parallel', 4), ('warm_parallel_repeat', 4)]:
        database = output / (mode + '.sqlite3')
        with sqlite3.connect(database) as connection:
            package = Path(scan_metadata.__file__).parent
            connection.executescript((package / 'desktop_initial_schema.sql').read_text())
            connection.executescript((package / 'desktop_schema.sql').read_text())
            connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'ready','now','now')", (str(output),))
        timings = {'mode': mode}
        started = time.perf_counter()
        def prepare(path):
            return scan_metadata.prepare_file(database, 'test', path, extract_metadata, lambda: None)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            prepared = list(executor.map(prepare, paths))
        timings['metadata_seconds'] = time.perf_counter() - started
        assert all(not item['error'] for item in prepared), prepared
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as executor:
            decoded = list(executor.map(load_audio_mono, paths))
        timings['decode_seconds'] = time.perf_counter() - started
        if baseline is None:
            baseline = decoded
        else:
            assert all(rate == reference_rate and np.array_equal(wave, reference) for (wave, rate), (reference, reference_rate) in zip(decoded, baseline))
        started = time.perf_counter()
        classifications = [ucs.classify(vector, top_k=5)[0] for vector in vectors]
        timings['ucs_seconds'] = time.perf_counter() - started
        started = time.perf_counter()
        with connect(database) as connection:
            for item, classification in zip(prepared, classifications):
                file_id = scan_metadata.persist_file(connection, 'test', item)
                top = classification[0]
                connection.execute('UPDATE audio_details SET ucs_catid=? WHERE file_id=?', (top['catid'], file_id))
        timings['database_seconds'] = time.perf_counter() - started
        timings['total_seconds'] = sum(value for key, value in timings.items() if key.endswith('_seconds'))
        started = time.perf_counter()
        reused = [prepare(path) for path in paths]
        assert all(item['reused'] for item in reused)
        timings['unchanged_metadata_check_seconds'] = time.perf_counter() - started
        report['runs'].append(timings)
        print(json.dumps(timings), flush=True)
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    assert before == [(path.stat().st_size, path.stat().st_mtime_ns) for path in paths]
    report['source_stat_unchanged'] = True
    report['decoded_samples_exactly_equal'] = True
    (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPORT=' + str((output / 'result.json').resolve()), flush=True)


if __name__ == '__main__':
    main()

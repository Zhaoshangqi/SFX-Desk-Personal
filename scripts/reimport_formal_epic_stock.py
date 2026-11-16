import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid

import numpy as np

from deploy_effective_scan_update import digest, require_closed
from verify_full_library_throughput import signatures, summarize
from verify_packaged_history import JsonlWorker


PROJECT = Path(__file__).resolve().parents[1]
DATA = Path('F:/SFX-Desk-Personal/data')
PACKAGE = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
LIBRARY_ID = '0ab4ec58-6dac-43ee-82d2-64281d3c5f98'
EXPECTED = 37369


def connect(database):
    return sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)


def protected_state(database, excluded):
    result = {}
    with connect(database) as connection:
        queries = {
            'libraries': 'SELECT * FROM libraries WHERE id<>? ORDER BY id',
            'files': 'SELECT * FROM audio_files WHERE library_id<>? ORDER BY id',
            'details': 'SELECT d.* FROM audio_details d JOIN audio_files f ON f.id=d.file_id WHERE f.library_id<>? ORDER BY d.file_id',
            'generations': 'SELECT * FROM vector_generations WHERE library_id<>? ORDER BY id',
            'vectors': 'SELECT r.* FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id WHERE g.library_id<>? ORDER BY r.generation_id,r.file_id',
        }
        for name, query in queries.items():
            checksum = hashlib.sha256()
            count = 0
            for row in connection.execute(query, (excluded,)):
                checksum.update((json.dumps(row, ensure_ascii=False) + '\n').encode('utf-8'))
                count += 1
            result[name] = {'rows': count, 'sha256': checksum.hexdigest()}
    return result


def library_vectors(database, library_id, backup=None):
    result = {}
    matrices = {}
    with connect(database) as connection:
        rows = connection.execute("SELECT f.path,g.matrix_path,r.row_index FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id JOIN audio_files f ON f.id=r.file_id WHERE g.state='active' AND f.library_id=? ORDER BY f.path", (library_id,))
        for path, matrix_name, position in rows:
            matrix = Path(matrix_name)
            if backup is not None:
                matrix = backup / matrix.relative_to(DATA)
            key = str(matrix)
            if key not in matrices:
                matrices[key] = np.memmap(matrix, dtype='<f4', mode='r').reshape(-1, 512)
            result[path] = matrices[key][position].copy()
    return result


def main():
    require_closed()
    database = DATA / 'app.sqlite3'
    manifest = json.loads((PROJECT / 'releases/pending-query-update-20261010/SFX-Desk-Personal-Pending-Query-Update-20261010.manifest.json').read_text())
    expected_worker = next(item['sha256'] for item in manifest['changedFiles'] if item['path'].endswith('sfx-worker.pkg'))
    assert digest(PACKAGE / 'resources/worker/sfx-worker.pkg') == expected_worker
    with connect(database) as connection:
        library = connection.execute('SELECT name,root_path,file_count FROM libraries WHERE id=?', (LIBRARY_ID,)).fetchone()
        assert library is not None and library[0] == 'Epic Stock' and library[2] == EXPECTED, library
        assert not connection.execute("SELECT 1 FROM ai_jobs WHERE state IN ('scanning','indexing','pausing','cancelling')").fetchone()
        assert connection.execute('SELECT count(*) FROM audio_files WHERE library_id=?', (LIBRARY_ID,)).fetchone()[0] == EXPECTED
    source = Path(library[1])
    output = Path('F:/SFX-Desk-Personal/backups') / ('epic-reimport-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    output.mkdir()
    saved = output / 'data'
    saved.mkdir()
    with connect(database) as connection, sqlite3.connect(saved / 'app.sqlite3') as destination:
        connection.backup(destination)
        assert destination.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
    managed = DATA / 'libraries' / LIBRARY_ID
    if managed.exists():
        assert managed.resolve().is_relative_to(DATA.resolve() / 'libraries')
        shutil.copytree(managed, saved / 'libraries' / LIBRARY_ID)
        for original in managed.rglob('*'):
            if original.is_file():
                assert digest(original) == digest(saved / original.relative_to(DATA))
    before_protected = protected_state(database, LIBRARY_ID)
    reference = library_vectors(saved / 'app.sqlite3', LIBRARY_ID, saved)
    assert len(reference) == EXPECTED
    inventory_started = time.perf_counter()
    before_sources = signatures(source)
    assert len(before_sources) == EXPECTED
    (output / 'source-signatures.json').write_text(json.dumps(before_sources), encoding='utf-8')
    baseline_path = Path('F:/SFX-Desk-Personal/backups/epic-reimport-20261010-104247-5acaae8a/report.json')
    baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
    assert baseline['passed'] and baseline['newLibraryId'] == LIBRARY_ID and baseline['source'] == str(source)
    report = {'passed': False, 'source': str(source), 'files': EXPECTED, 'backup': str(output), 'workerSha256': expected_worker, 'preliminaryInventorySeconds': time.perf_counter() - inventory_started, 'timingScope': 'Formal populated database: start_scan through completed save/refresh; model initialization included; backup and preliminary source inventory excluded; no desktop UI or disk-cache flush', 'baselineSeconds': baseline['seconds'], 'baselineReport': str(baseline_path), 'comparisonCaveat': 'Both runs rebuilt the same library in the populated formal database with the other five libraries preserved; network and OS cache conditions not fixed; not a repeated controlled A/B.'}
    def save():
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    print(json.dumps({'backup': str(output), 'source': str(source), 'files': EXPECTED, 'state': 'backed_up'}), flush=True)
    require_closed()
    environment = dict(os.environ, PYTHONHOME='', PYTHONPATH='', SFX_DISABLE_SEARCH_WARMUP='1', TEMP=str(output), TMP=str(output))
    for name in ('SFX_SCAN_PIPELINE', 'SFX_SCAN_METADATA_WORKERS', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH', 'SFX_SCAN_PREFETCH_RESAMPLE', 'SFX_SCAN_PIPELINE_BATCH', 'SFX_FAST_AUDIO_ARTIFACT_ROOT'):
        environment.pop(name, None)
    worker = JsonlWorker([str(PACKAGE / 'resources/worker/sfx-worker.exe'), '--data', str(DATA), '--models', str(PACKAGE / 'resources/models')], output, environment, 'formal-reimport')
    samples = []
    try:
        worker.request('health', timeout=180)
        removal = worker.request('remove_library', {'library_id': LIBRARY_ID}, timeout=180)
        assert removal['removedFiles'] == EXPECTED and removal['sourceAudioDeleted'] is False and not removal['cleanupWarnings'], removal
        report['removal'] = removal
        assert protected_state(database, LIBRARY_ID) == before_protected
        save()
        started = time.perf_counter()
        job = worker.request('start_scan', {'root': str(source)}, timeout=180)
        report['job'] = job
        save()
        next_notice = 0
        while time.perf_counter() - started < 7200:
            status = next(item for item in worker.request('jobs', timeout=180) if item['id'] == job['jobId'])
            elapsed = time.perf_counter() - started
            sample = {'seconds': elapsed, 'state': status['state'], 'progress': status['progress']}
            samples.append(sample)
            with (output / 'progress.jsonl').open('a', encoding='utf-8') as progress:
                progress.write(json.dumps(sample, ensure_ascii=False) + '\n')
            if elapsed >= next_notice:
                print(json.dumps({'seconds': round(elapsed, 1), 'state': status['state'], 'stage': status['progress']['stage'], 'discovered': status['progress']['discovered'], 'vectors': status['progress']['vectors'], 'ucs': status['progress']['ucs']}), flush=True)
                next_notice = elapsed + 60
            if status['state'] in ('failed', 'paused', 'cancelled'):
                raise RuntimeError(str(status))
            if status['state'] == 'completed' and status['progress']['stage'] == 'completed':
                break
            time.sleep(1)
        report.update(seconds=time.perf_counter() - started, finalStatus=status, segments=summarize(samples, EXPECTED))
        save()
        assert status['state'] == 'completed'
        for stage in ('vectors', 'ucs'):
            assert status['progress'][stage]['written'] == EXPECTED and status['progress'][stage]['failed'] == 0
        assert status['progress']['vectors']['reused'] == 0
        worker.eof()
        with connect(database) as connection:
            current_id, count = connection.execute('SELECT id,file_count FROM libraries WHERE root_path=?', (str(source),)).fetchone()
            assert count == EXPECTED
            assert connection.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        current = library_vectors(database, current_id)
        report['rawBitParity'] = current.keys() == reference.keys() and all(np.array_equal(current[path].view('u4'), reference[path].view('u4')) for path in reference)
        report['otherLibrariesUnchanged'] = protected_state(database, current_id) == before_protected
        report['sourceSignaturesUnchanged'] = signatures(source) == before_sources
        log = (output / 'formal-reimport.stderr.log').read_text(encoding='utf-8')
        report['cudaActive'] = "CLAP audio actual providers: ['CUDAExecutionProvider'" in log
        report['fastAudioAccepted'] = 'CLAP fast audio accepted;' in log
        report['elapsedReductionPercent'] = (1 - report['seconds'] / report['baselineSeconds']) * 100
        report['performanceImproved'] = report['seconds'] < report['baselineSeconds']
        report['filesPerSecond'] = EXPECTED / report['seconds']
        report['worker'] = worker.record
        report['newLibraryId'] = current_id
        report['passed'] = all(report[key] for key in ('rawBitParity', 'otherLibrariesUnchanged', 'sourceSignaturesUnchanged', 'cudaActive', 'fastAudioAccepted'))
        assert report['passed'], report
        require_closed()
    except BaseException as error:
        report['error'] = repr(error)
        raise
    finally:
        worker.cleanup()
        report['worker'] = worker.record
        save()
        (PROJECT / 'reports' / (output.name + '.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('REPORT=' + str(output / 'report.json'), flush=True)
    print(json.dumps({key: report[key] for key in ('passed', 'seconds', 'elapsedReductionPercent', 'rawBitParity', 'otherLibrariesUnchanged', 'sourceSignaturesUnchanged')}), flush=True)


if __name__ == '__main__':
    main()

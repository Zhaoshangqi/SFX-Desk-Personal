import json
from pathlib import Path
import sqlite3
import time
import uuid

from deploy_effective_scan_update import digest, require_closed
from sfx_model_kit.desktop_indexer import EXTENSIONS
from verify_network_package import scan


def signatures(root):
    return sorted((str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in root.rglob('*') if path.is_file() and path.suffix.lower() in EXTENSIONS)


def summarize(samples, total):
    crossings = []
    for fraction in (0, .1, .25, .5, .75, .9, 1):
        target = total * fraction
        selected = next((sample for sample in samples if sample['progress']['vectors']['processed'] >= target), None)
        if selected is not None:
            crossings.append({'fraction': fraction, 'seconds': selected['seconds'], 'processed': selected['progress']['vectors']['processed']})
    intervals = []
    for start, end in zip(crossings, crossings[1:]):
        seconds = end['seconds'] - start['seconds']
        intervals.append({'from': start['fraction'], 'to': end['fraction'], 'seconds': seconds, 'filesPerSecond': (end['processed'] - start['processed']) / seconds if seconds > 0 else None})
    transitions = []
    previous = None
    for sample in samples:
        stage = sample['progress']['stage']
        if stage != previous:
            transitions.append({'stage': stage, 'seconds': sample['seconds'], 'processedVectors': sample['progress']['vectors']['processed']})
            previous = stage
    return {'crossings': crossings, 'intervals': intervals, 'stageTransitions': transitions, 'caveat': 'Different file durations and storage locations confound segment rates; not a controlled database-size causal comparison.'}


def main():
    require_closed()
    project = Path(__file__).resolve().parents[1]
    package = Path('F:/SFX-Desk-Personal/app-library-controls-v31')
    database = Path('F:/SFX-Desk-Personal/data/app.sqlite3')
    database_hash = digest(database)
    worker_hash = digest(package / 'resources/worker/sfx-worker.pkg')
    if worker_hash != '0858fd77ad6315c8c3dcba6cfdd4cc53b992c213cd2faa43b4e738c105ec606c':
        raise RuntimeError('Expected deployed package not installed')
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as connection:
        source_path, recorded_count = connection.execute("SELECT root_path,file_count FROM libraries WHERE name='Epic Stock'").fetchone()
    source = Path(source_path)
    output = Path('F:/SFX-Scan-Isolated-QA') / ('full-library-' + uuid.uuid4().hex[:10])
    output.mkdir()
    report = {'passed': False, 'source': str(source), 'formalWorkerSha256': worker_hash, 'database': 'Fresh isolated QA database; production database read-only', 'timingScope': 'start_scan through completed save and refresh, model initialization included; preliminary inventory excluded; no desktop UI, no cache flush'}
    try:
        inventory_started = time.perf_counter()
        before = signatures(source)
        report.update(files=len(before), recordedFiles=recorded_count, bytes=sum(record[1] for record in before), preliminaryInventorySeconds=time.perf_counter() - inventory_started)
        if len(before) != recorded_count:
            raise RuntimeError('Source count changed; inspect before benchmarking')
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'files': len(before), 'bytes': report['bytes'], 'report': str(output / 'report.json')}), flush=True)
        result, current = scan(package, source, output / 'run', len(before), shared_model_root=package / 'resources/models', timeout_seconds=7200, record_progress=True)
        report['run'] = {key: value for key, value in result.items() if key != 'samples'}
        report['segments'] = summarize(result['samples'], len(before))
        report['persistedDetails'] = len(current[0])
        report['persistedVectors'] = len(current[1])
        numpy = __import__('numpy')
        report['vectorMaxNormError'] = float(numpy.max(numpy.abs(numpy.linalg.norm(current[2], axis=1) - 1)))
        report['finiteNormalizedVectors'] = bool(numpy.isfinite(current[2]).all() and report['vectorMaxNormError'] < 1e-5)
        report['sourceSignaturesUnchanged'] = signatures(source) == before
        report['formalDatabaseUnchanged'] = digest(database) == database_hash
        report['formalWorkerUnchanged'] = digest(package / 'resources/worker/sfx-worker.pkg') == worker_hash
        report['passed'] = all((report['sourceSignaturesUnchanged'], report['formalDatabaseUnchanged'], report['formalWorkerUnchanged'], report['finiteNormalizedVectors'], report['persistedVectors'] == len(before), result['exitCode'] == 0))
        if not report['passed']:
            raise RuntimeError('Full-library acceptance gate failed')
        require_closed()
    except BaseException as error:
        report['error'] = repr(error)
        raise
    finally:
        destination = output / 'report.json'
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        (project / 'reports' / (output.name + '.json')).write_text(destination.read_text(encoding='utf-8'), encoding='utf-8')
        print('REPORT=' + str(destination), flush=True)


if __name__ == '__main__':
    main()

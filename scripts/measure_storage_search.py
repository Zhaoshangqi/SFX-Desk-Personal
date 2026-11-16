import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid

from benchmark_scalable_service import backup_sqlite, isolated_sqlite


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / '.cache/scalable-service-current-repeat-20260922/current/optimized/data'
MODELS = ROOT / 'portable-candidates/history-first-page-20260928-v28/SFX Desk Personal/resources/models'
QUERIES = ('远处的左轮手枪开火', '清晨鸟在树枝上鸣叫', '沉重的金属链拖过地板', '雨滴落在铁皮棚顶上')


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare(target):
    import onnxruntime as ort
    from sfx_model_kit.prepared_sessions import binding

    if target.parent != Path('F:/') or not target.name.startswith('SFX-Desk-Speed-Test-') or target.exists():
        raise ValueError('Use a new direct F: test directory')
    target.mkdir()
    model_target = target / 'models'
    shutil.copytree(MODELS, model_target, ignore=shutil.ignore_patterns('*.prepared.json', 'verified-installation.json'))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    for relative in ('translation/encoder.onnx', 'translation/decoder.onnx', 'onnx/quantized/clap_text_encoder_f16.onnx'):
        source, copied = MODELS / relative, model_target / relative
        for original, destination in ((source, copied), (source.with_suffix('.prepared.ort'), copied.with_suffix('.prepared.ort'))):
            assert checksum(original) == checksum(destination)
        with copied.with_suffix('.prepared.json').open('x', encoding='utf8') as stream:
            json.dump(binding(copied, copied.with_suffix('.prepared.ort'), options), stream)
    data = target / 'data'
    data.mkdir()
    for name in ('app.sqlite3', 'semantic-text-v1.sqlite3'):
        backup_sqlite(SOURCE / name, data / name)
    vectors = data / 'vectors'
    vectors.mkdir()
    copied_vectors = {}
    with closing(sqlite3.connect(data / 'app.sqlite3')) as connection, connection:
        rows = connection.execute('SELECT id,matrix_path,ids_path FROM vector_generations WHERE state=?', ('active',)).fetchall()
        for generation, matrix, identifiers in rows:
            changes = []
            for position, value in enumerate((matrix, identifiers)):
                source = Path(value).resolve()
                if not source.is_relative_to(ROOT) or not source.is_file():
                    raise ValueError('Vector input outside project or unavailable')
                destination = vectors / (generation + ('.bin' if position == 0 else '.json'))
                shutil.copyfile(source, destination)
                assert checksum(source) == checksum(destination)
                changes.append(str(destination))
                copied_vectors[str(source)] = str(destination)
            connection.execute('UPDATE vector_generations SET matrix_path=?,ids_path=? WHERE id=?', (*changes, generation))
    with closing(sqlite3.connect(data / 'semantic-text-v1.sqlite3')) as connection, connection:
        connection.execute('UPDATE binding SET database_path=?', (str(data / 'app.sqlite3'),))
    setup = dict(data=str(data), models=str(model_target), originalData=str(SOURCE), vectors=copied_vectors,
                 audioMoved=False, productionProfileChanged=False)
    (target / 'setup.json').write_text(json.dumps(setup, ensure_ascii=False, indent=2), encoding='utf8')
    print(target / 'setup.json', flush=True)


def child(data, models, output):
    from sfx_model_kit.desktop_service import DesktopService
    started = time.perf_counter()
    with isolated_sqlite(data):
        service = DesktopService(data, models)
        token = uuid.uuid4().hex
        report = dict(data=str(data), samples=[])
        try:
            service.translation_restart.path = data / 'cache' / (token + '-translation.sqlite3')
            service.models()._text_restart._cache.path = data / 'cache' / (token + '-text.sqlite3')
            service.start_search_warmup()
            deadline = time.monotonic() + 180
            while service.search_warmup.status()['state'] != 'ready':
                status = service.search_warmup.status()
                if status['state'] in ('partial', 'closed', 'cancelled') or time.monotonic() >= deadline:
                    raise RuntimeError(str(status))
                time.sleep(.02)
            report['serviceToReadyMs'] = (time.perf_counter() - started) * 1000
            for query in QUERIES:
                first = time.perf_counter()
                result = service.search(query, retrieval_policy=dict(version=1, mode='focused'), limit=200)
                elapsed = (time.perf_counter() - first) * 1000
                assert result['totalIsExact'] and not result['approximate']
                digest = hashlib.sha256(service.search_sessions.get(result['sessionId']).rows.tobytes()).hexdigest()
                metadata = hashlib.sha256(json.dumps(result['results'], ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()
                repeated = service.search(query, retrieval_policy=dict(version=1, mode='focused'), limit=200)
                assert hashlib.sha256(service.search_sessions.get(repeated['sessionId']).rows.tobytes()).hexdigest() == digest
                report['samples'].append(dict(query=query, firstMs=elapsed, repeatedMs=repeated['performance']['totalMs'],
                                              performance=result['performance'], digest=digest, metadataDigest=metadata))
        finally:
            service.close()
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare', type=Path)
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--data', type=Path)
    parser.add_argument('--models', type=Path)
    parser.add_argument('--output', type=Path)
    arguments = parser.parse_args()
    if arguments.prepare:
        prepare(arguments.prepare.resolve())
    elif arguments.child:
        child(arguments.data, arguments.models, arguments.output)
    elif arguments.compare:
        target = arguments.compare.resolve()
        setup = json.loads((target / 'setup.json').read_text(encoding='utf8'))
        if target.parent != Path('F:/') or not target.name.startswith('SFX-Desk-Speed-Test-'):
            raise ValueError('Not an approved F: test directory')
        environment = dict(os.environ, SFX_PREPARE_MATERIAL_RECORDS='0', SFX_DISABLE_SEARCH_WARMUP='0',
                           SFX_NATIVE_MAPPED_MODELS='0', SFX_SEARCH_DETAIL_TIMING='1')
        trial = target / ('trial-' + uuid.uuid4().hex[:8])
        trial.mkdir()
        reports = []
        for position, label in enumerate(('HDD', 'SSD', 'SSD', 'HDD')):
            data, models = (SOURCE, MODELS) if label == 'HDD' else (Path(setup['data']), Path(setup['models']))
            output = trial / f'{position}-{label}.json'
            subprocess.run([sys.executable, __file__, '--child', '--data', str(data), '--models', str(models), '--output', str(output)], env=environment, check=True)
            result = json.loads(output.read_text(encoding='utf8'))
            result['label'] = label
            reports.append(result)
            print(label, result['serviceToReadyMs'], [round(sample['firstMs'], 2) for sample in result['samples']], flush=True)
        expected = [(row['digest'], row['metadataDigest']) for row in reports[0]['samples']]
        assert all([(row['digest'], row['metadataDigest']) for row in report['samples']] == expected for report in reports)
        (trial / 'report.json').write_text(json.dumps(dict(fullParity=True, reports=reports,
            boundary='Source backend after full readiness; fresh translation/text caches in each process; four alternating medium trials; no OS-cache flush or UI timing. SSD uses copied test data/models, not moved audio.'), ensure_ascii=False, indent=2), encoding='utf8')
        print(trial / 'report.json', flush=True)
    else:
        parser.error('Choose prepare, compare, or child')


if __name__ == '__main__':
    main()

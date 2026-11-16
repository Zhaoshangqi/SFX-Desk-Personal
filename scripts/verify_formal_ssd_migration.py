import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from contextlib import closing

from verify_packaged_history import JsonlWorker


ROOT = Path(__file__).resolve().parents[1]
TARGET = Path('F:/SFX-Desk-Personal')
QUERIES = ('远处的左轮手枪开火', '清晨鸟在树枝上鸣叫', '沉重的金属链拖过地板', '雨滴落在铁皮棚顶上')


def personal_fingerprint(connection):
    result = {}
    for table in ('favorites', 'file_tags', 'saved_searches', 'collections', 'playlist_items',
                  'library_favorites', 'layer_projects', 'render_jobs', 'effect_presets'):
        rows = sorted(repr(row) for row in connection.execute('SELECT * FROM ' + table))
        result[table] = hashlib.sha256('\n'.join(rows).encode('utf8')).hexdigest()
    result['workspace'] = connection.execute("SELECT value_json FROM app_settings WHERE key='library_workspaces_v1'").fetchall()
    hasher = hashlib.sha256()
    for row in connection.execute('SELECT id,library_id,path,parent_path FROM audio_files ORDER BY id'):
        hasher.update(repr(row).encode('utf8'))
    result['audioPaths'] = hasher.hexdigest()
    return result


def main():
    copy_report = json.loads((ROOT / '.cache/formal-ssd-migration-20260928.json').read_text(encoding='utf8'))
    assert copy_report['state'] == 'verified-copy-not-activated'
    output = ROOT / '.cache/formal-ssd-validation-20260928'
    output.mkdir(exist_ok=True)
    data = TARGET / 'data'
    models = TARGET / 'app/resources/models'
    original = ROOT / 'personal-data/default/app.sqlite3'
    wal = Path(str(original) + '-wal')
    assert not wal.exists() or wal.stat().st_size == 0
    with closing(sqlite3.connect(original.as_uri() + '?mode=ro&immutable=1', uri=True)) as connection:
        personal = personal_fingerprint(connection)
    with closing(sqlite3.connect(data / 'app.sqlite3')) as connection:
        assert personal_fingerprint(connection) == personal
    environment = dict(os.environ, PYTHONHOME='', PYTHONPATH='', TEMP=str(output), TMP=str(output),
                       SFX_DISABLE_SEARCH_WARMUP='0', SFX_NATIVE_MAPPED_MODELS='0', SFX_PREPARE_MATERIAL_RECORDS='0',
                       SFX_SEARCH_DETAIL_TIMING='1')
    report = dict(samples=[], boundary='Formal migrated packaged backend, after readiness; not native UI timing or OS-cache-cold timing')
    started = time.perf_counter()
    worker = JsonlWorker([str(TARGET / 'app/resources/worker/sfx-worker.exe'), '--data', str(data), '--models', str(models)],
                         output, environment, 'migration')
    try:
        deadline = time.monotonic() + 240
        while True:
            health = worker.request('health', timeout=90)
            assert Path(health['dataRoot']) == data and Path(health['modelRoot']) == models
            if health['searchWarmup']['state'] == 'ready':
                break
            if health['searchWarmup']['state'] in ('partial', 'cancelled', 'closed') or time.monotonic() >= deadline:
                raise RuntimeError(str(health['searchWarmup']))
            time.sleep(.2)
        report.update(launchToReadyMs=(time.perf_counter() - started) * 1000, health=health)
        browse = worker.request('search', dict(query='', limit=200), timeout=30)
        assert browse['results'] and browse['total'] > 200
        report['browseTotal'] = browse['total']
        baseline = json.loads((ROOT / '.cache/ready-search-24c8917d/report.json').read_text(encoding='utf8'))
        fields = ('id', 'score', 'keywordScore', 'semanticScore')
        for query, expected in zip(QUERIES, baseline['samples'], strict=True):
            assert query == expected['query']
            params = dict(query=query, mode='hybrid', retrieval_policy=dict(version=1, mode='focused'), limit=200)
            begin = time.perf_counter()
            result = worker.request('search', params, timeout=60)
            first = (time.perf_counter() - begin) * 1000
            begin = time.perf_counter()
            repeated = worker.request('search', params, timeout=60)
            repeat = (time.perf_counter() - begin) * 1000
            for response in (result, repeated):
                assert response['totalIsExact'] and not response['approximate']
                assert response['total'] == expected['result']['total']
                assert [tuple(row.get(field) for field in fields) for row in response['results']] == [
                    tuple(row.get(field) for field in fields) for row in expected['result']['results']]
            report['samples'].append(dict(query=query, firstMs=first, repeatMs=repeat, result=result))
            print(query, round(first, 2), round(repeat, 2), flush=True)
        worker.eof()
        with closing(sqlite3.connect(data / 'app.sqlite3')) as connection:
            assert personal_fingerprint(connection) == personal
            assert connection.execute('SELECT count(*) FROM audio_files').fetchone()[0] == copy_report['audioCount']
            assert [list(row) for row in connection.execute('SELECT id,name,root_path FROM libraries ORDER BY id')] == copy_report['libraries']
            assert connection.execute('PRAGMA quick_check').fetchall() == [('ok',)]
        report['passed'] = True
        report['personalDataAndAudioPathsUnchanged'] = True
    finally:
        worker.cleanup()
        report['worker'] = worker.record
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()

import hashlib
import argparse
import json
import os
from pathlib import Path
import sys
import uuid

from verify_packaged_history import JsonlWorker


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_desktop_store import fixture_store
from sfx_model_kit.desktop_store import connect, import_soundseeker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', type=Path, default=ROOT / '.cache/gpu-worker-dist/sfx-worker/sfx-worker.exe')
    arguments = parser.parse_args()
    output = ROOT / '.cache' / ('packaged-library-removal-' + uuid.uuid4().hex[:8])
    output.mkdir()
    database, source = fixture_store.__wrapped__(output)
    import_soundseeker(database, database.parent, source, {'test': 'fixture'})
    audio = output / 'original-audio'
    audio.mkdir()
    with connect(database) as connection:
        library = connection.execute('SELECT id FROM libraries').fetchone()[0]
        for file_id, name in connection.execute('SELECT id,file_name FROM audio_files').fetchall():
            path = audio / name
            path.write_bytes(b'fixture-original-do-not-delete')
            connection.execute('UPDATE audio_files SET path=?,parent_path=? WHERE id=?', (str(path), str(audio), file_id))
        connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES('cancel-test',?,'paused','now')", (library,))
    originals = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in audio.iterdir()}
    environment = dict(os.environ, PYTHONPATH='', PYTHONHOME='', SFX_DISABLE_SEARCH_WARMUP='1', TEMP=str(output), TMP=str(output))
    worker = JsonlWorker([str(arguments.worker), '--data', str(database.parent),
                         '--models', str(output / 'unused-models')], output, environment, 'library-removal')
    report = {'testData': str(output), 'realLibrariesTouched': False}
    try:
        assert worker.request('health', timeout=60)['files'] == 3
        group = worker.request('save_workspace', dict(name='Fixture only', library_ids=[library]))['workspaces'][0]
        worker.request('select_workspace', dict(workspace_id=group['id']))
        worker.request('control_job', dict(job_id='cancel-test', action='cancel'))
        assert worker.request('jobs')[0]['state'] == 'cancelled'
        assert worker.request('health')['files'] == 3
        result = worker.request('remove_library', dict(library_id=library), timeout=30)
        assert result['removed'] and not result['cleanupWarnings'] and not result['sourceAudioDeleted']
        assert worker.request('health')['files'] == 0
        assert worker.request('list_workspaces') == {'workspaces': [{**group, 'libraryIds': []}], 'activeId': group['id']}
        assert worker.request('jobs') == []
        assert worker.request('search', dict(query=''))['total'] == 0
        worker.eof()
        assert originals == {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in audio.iterdir()}
        report['passed'] = True
    finally:
        worker.cleanup()
        report['worker'] = worker.record
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        print(output / 'report.json', flush=True)


if __name__ == '__main__':
    main()

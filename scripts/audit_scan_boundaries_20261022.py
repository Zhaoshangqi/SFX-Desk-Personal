import json
import errno
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

import sfx_model_kit.desktop_indexer as indexer
from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect


def probe(root, case):
    directory = root / case
    source = directory / 'source'
    source.mkdir(parents=True)
    sf.write(source / 'first.wav', np.zeros(480), 48000)
    sf.write(source / 'second.wav', np.zeros(480), 48000)
    if case == 'appledouble':
        (source / '._first.wav').write_bytes(b'\x00\x05\x16\x07' + bytes(78))
    data = directory / 'data'
    data.mkdir()
    initial = Path(__file__).resolve().parents[1] / 'desktop/src-tauri/src/db/migrations/0001_initial.sql'
    with sqlite3.connect(data / 'app.sqlite3') as connection:
        connection.executescript(initial.read_text(encoding='utf8'))
    service = DesktopService(data, directory / 'models')
    original = indexer.persist_file
    deleted = False

    def persist(connection, library_id, prepared):
        nonlocal deleted
        if not deleted and case in ('partial_write', 'disk_full', 'database_locked'):
            deleted = True
            if case == 'disk_full':
                raise OSError(errno.ENOSPC, 'Synthetic full disk')
            if case == 'database_locked':
                raise sqlite3.OperationalError('Synthetic database lock')
            original(connection, library_id, prepared)
            raise ValueError('Synthetic file changed after partial persistence')
        if case == 'disappears_before_commit' and not deleted:
            deleted = True
            prepared['path'].unlink()
        return original(connection, library_id, prepared)

    try:
        with patch.object(indexer, 'persist_file', persist), patch.object(service.jobs, '_index', lambda *args: None):
            service.jobs.start(str(source))
            service.jobs.thread.join(timeout=30)
            if service.jobs.thread.is_alive():
                raise RuntimeError('Probe did not finish within 30 seconds')
        with connect(service.database) as connection:
            job = dict(connection.execute('SELECT state,error FROM ai_jobs').fetchone())
            files = [row[0] for row in connection.execute('SELECT file_name FROM audio_files')]
        return {'case': case, 'job': job, 'indexedFiles': files,
                'remainingRealAudio': len(list(source.glob('[!._]*.wav')))}
    finally:
        service.close()


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1] / '.cache' / 'audit-20261022'
    root.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='scan-boundaries-', dir=root))
    results = [probe(directory, case) for case in ('disappears_before_commit', 'appledouble')]
    report = {'directory': str(directory), 'results': results,
              'scope': 'Isolated metadata/discovery probes; vector inference intentionally stubbed'}
    (directory / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(report, ensure_ascii=True, indent=2))

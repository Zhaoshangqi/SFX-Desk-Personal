import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from contextlib import ExitStack, closing

from sfx_model_kit.data_ownership import open_lease
from sfx_model_kit.desktop_store import rebase_managed_generations


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'personal-data/default'
PACKAGE = ROOT / 'portable-candidates/history-first-page-20260928-v28/SFX Desk Personal'
TARGET = Path('F:/SFX-Desk-Personal')
REPORT = ROOT / '.cache/formal-ssd-migration-20260928.json'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def copy_verified(source, destination, records):
    destination.mkdir(parents=True)
    for directory, directories, files in os.walk(source):
        parent = Path(directory)
        for name in directories:
            child = parent / name
            if child.is_symlink() or child.stat().st_file_attributes & 1024:
                raise ValueError(f'Reparse directory: {child}')
            (destination / child.relative_to(source)).mkdir(exist_ok=True)
        for name in files:
            original = parent / name
            if parent == SOURCE and name in ('.desktop-owner.lock', '.worker-owner.lock'):
                continue
            before = original.stat()
            if original.is_symlink() or before.st_file_attributes & 1024:
                raise ValueError(f'Reparse file: {original}')
            copied = destination / original.relative_to(source)
            hasher = hashlib.sha256()
            with original.open('rb') as reader, copied.open('xb') as writer:
                while block := reader.read(8 * 1024 * 1024):
                    hasher.update(block)
                    writer.write(block)
            shutil.copystat(original, copied)
            after = original.stat()
            assert (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns)
            assert digest(copied) == hasher.hexdigest(), str(copied)
            records.append(dict(source=str(original), target=str(copied), size=after.st_size,
                                mtime=after.st_mtime_ns, sha256=hasher.hexdigest()))
            if len(records) % 1000 == 0:
                print('Verified files', len(records), flush=True)


def main():
    assert not TARGET.exists(), 'Migration target already exists; do not overwrite'
    assert shutil.disk_usage('F:/').free > 30 * 1024 ** 3
    records = []
    report = dict(source=str(SOURCE), target=str(TARGET), state='copying', files=records)
    with ExitStack() as stack:
        stack.enter_context(open_lease(SOURCE / '.desktop-owner.lock'))
        stack.enter_context(open_lease(SOURCE / '.worker-owner.lock'))
        TARGET.mkdir()
        try:
            copy_verified(PACKAGE, TARGET / 'app', records)
            print('Package verified', flush=True)
            copy_verified(SOURCE, TARGET / 'data', records)
            print('Profile verified', flush=True)
            data = TARGET / 'data'
            with closing(sqlite3.connect(data / 'app.sqlite3')) as connection:
                assert connection.execute('PRAGMA quick_check').fetchall() == [('ok',)]
                report['audioCount'] = connection.execute('SELECT count(*) FROM audio_files').fetchone()[0]
                report['libraries'] = connection.execute('SELECT id,name,root_path FROM libraries ORDER BY id').fetchall()
                report['tables'] = {name: connection.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
                                    for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%fts%'").fetchall()}
            report['rebasedGenerations'] = rebase_managed_generations(data / 'app.sqlite3', data)
            with closing(sqlite3.connect(data / 'app.sqlite3')) as connection, connection:
                for matrix, identifiers in connection.execute("SELECT matrix_path,ids_path FROM vector_generations WHERE state='active'"):
                    assert Path(matrix).is_relative_to(data) and Path(matrix).is_file(), matrix
                    assert Path(identifiers).is_relative_to(data) and Path(identifiers).is_file(), identifiers
                for cache_key, proxy in connection.execute('SELECT cache_key,proxy_path FROM preview_cache').fetchall():
                    if Path(proxy).is_relative_to(SOURCE):
                        connection.execute('UPDATE preview_cache SET proxy_path=? WHERE cache_key=?',
                                           (str(data / Path(proxy).relative_to(SOURCE)), cache_key))
            for name in ('semantic-text-v1.sqlite3', 'search-history.sqlite3', 'search-tree.sqlite3'):
                with closing(sqlite3.connect(data / name)) as connection, connection:
                    assert connection.execute('PRAGMA quick_check').fetchall() == [('ok',)], name
                    if name == 'semantic-text-v1.sqlite3':
                        connection.execute('UPDATE binding SET database_path=?', (str(data / 'app.sqlite3'),))
            import onnxruntime as ort
            from sfx_model_kit.prepared_sessions import binding
            assert ort.__version__ == '1.23.2'
            options = ort.SessionOptions()
            options.intra_op_num_threads = 4
            models = TARGET / 'app/resources/models'
            for relative in ('translation/encoder.onnx', 'translation/decoder.onnx', 'onnx/quantized/clap_text_encoder_f16.onnx'):
                old = PACKAGE / 'resources/models' / relative
                new = models / relative
                expected = json.loads(old.with_suffix('.prepared.json').read_text(encoding='utf8'))
                assert expected == binding(old, old.with_suffix('.prepared.ort'), options)
                new.with_suffix('.prepared.json').write_text(json.dumps(binding(new, new.with_suffix('.prepared.ort'), options)), encoding='utf8')
            (TARGET / 'app/data-location.json').write_text(json.dumps(dict(version=1, dataRoot=str(data))), encoding='utf8')
            for record in records:
                source = Path(record['source']).stat()
                assert (source.st_size, source.st_mtime_ns) == (record['size'], record['mtime']), record['source']
            report['state'] = 'verified-copy-not-activated'
            print(report['state'], report['audioCount'], report['rebasedGenerations'], flush=True)
        finally:
            REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()

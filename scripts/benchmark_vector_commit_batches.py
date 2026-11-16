import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time
from types import SimpleNamespace

import numpy as np

from sfx_model_kit.desktop_indexer import IndexManager
from sfx_model_kit.desktop_store import connect


def snapshot(database):
    with connect(database) as connection:
        details = [tuple(row) for row in connection.execute('SELECT file_id,ucs_catid,ucs_category,ucs_subcategory,ucs_confidence,metadata_json FROM audio_details ORDER BY file_id')]
        rows = connection.execute("SELECT r.file_id,r.row_index,g.matrix_path FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id ORDER BY r.file_id").fetchall()
        matches = connection.execute("SELECT count(*) FROM detail_fts WHERE detail_fts MATCH 'AIR'").fetchone()[0]
    digest = hashlib.sha256()
    matrices = {}
    for row in rows:
        if row['matrix_path'] not in matrices:
            matrices[row['matrix_path']] = Path(row['matrix_path']).read_bytes()
        offset = row['row_index'] * 2048
        digest.update(matrices[row['matrix_path']][offset:offset + 2048])
    return details, [row['file_id'] for row in rows], digest.hexdigest(), matches


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--padding-rows', type=int, default=100000)
    parser.add_argument('--files', type=int, default=4096)
    options = parser.parse_args()
    assert 0 <= options.padding_rows <= 1000000 and 16 <= options.files <= 16384
    root = Path('F:/SFX-Scan-Isolated-QA') / ('commit-batches-' + str(time.time_ns()))
    root.mkdir()
    source = root / 'synthetic-stat-fixtures'
    source.mkdir()
    package = Path(__file__).resolve().parents[1] / 'src/sfx_model_kit'
    template = root / 'template.sqlite3'
    vector = np.zeros(512, np.float32)
    vector[0] = 1
    classification = [{'catid': 'AIRBlow', 'category_en': 'AIR', 'subcategory_en': 'BLOW', 'confidence': .7}]
    records = []
    with sqlite3.connect(template) as connection:
        for name in ('desktop_initial_schema.sql', 'desktop_schema.sql'):
            connection.executescript((package / name).read_text())
        connection.execute("INSERT INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES('test','test',?,'ready','now','now')", (str(source),))
        insert = 'INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,available,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)'
        for position in range(options.padding_rows):
            connection.execute(insert, (position + 1, 'test', str(root / 'offline-padding' / f'{position}.wav'), f'{position}.wav', str(position), '.wav', str(root / 'offline-padding'), 0, 0, 0, 'now'))
        for position in range(options.files):
            path = source / f'{position}.wav'
            path.write_bytes(b'isolated stat fixture; not an audio decoding benchmark')
            stat = path.stat()
            identifier = options.padding_rows + position + 1
            connection.execute(insert, (identifier, 'test', str(path), path.name, path.stem, '.wav', str(source), stat.st_size, stat.st_mtime_ns, 1, 'now'))
            records.append((identifier, vector, classification, (stat.st_size, stat.st_mtime_ns)))
    expected = None
    report = dict(scope='Synthetic vector/UCS/FTS durable commit only; actual model inference, decoding, metadata extraction, progress and compaction excluded; not full ingestion throughput', files=options.files, padding_rows=options.padding_rows, runs=[])
    for position, batch_size in enumerate((16, 128, 128, 16)):
        data = root / str(position)
        data.mkdir()
        database = data / 'app.sqlite3'
        shutil.copyfile(template, database)
        manager = IndexManager(SimpleNamespace(database=database, data_root=data))
        started = time.perf_counter()
        for offset in range(0, len(records), batch_size):
            manager._commit_vectors('test', records[offset:offset + batch_size], {'fixture': 'same'})
        elapsed = time.perf_counter() - started
        actual = snapshot(database)
        if expected is None:
            expected = actual
        assert actual == expected and len(actual[1]) == options.files and actual[3] == options.files
        with connect(database) as connection:
            generations = connection.execute('SELECT count(*) FROM vector_generations').fetchone()[0]
        trial = dict(batch_size=batch_size, seconds=elapsed, generations=generations, exact_vector_metadata_fts_parity=True)
        report['runs'].append(trial)
        (root / 'report.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(trial), flush=True)
    assert all((Path(row_path).stat().st_size, Path(row_path).stat().st_mtime_ns) == before for row_path, before in ((source / f'{position}.wav', record[3]) for position, record in enumerate(records)))
    print('REPORT=' + str(root / 'report.json'), flush=True)


if __name__ == '__main__':
    main()

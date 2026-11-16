import argparse
import json
from pathlib import Path

import numpy as np

from diagnose_retrieval_projection import read_snapshot


def fuse(semantic, raw_text):
    normalized = {}
    if raw_text:
        low = min(score for _, score in raw_text)
        high = max(score for _, score in raw_text)
        normalized = {key: (high - score) / (high - low) if high - low > 1e-9 else 1.0
                      for key, score in raw_text}
    maximum = max(0.0, max(semantic.values(), default=0.0))
    alpha = 0.7 if maximum >= 0.7 else 0.5
    relative_threshold = maximum * 0.55
    output = {}
    for key, cosine in semantic.items():
        lexical = normalized.get(key, 0.0)
        gate = (cosine / relative_threshold) ** 2 if relative_threshold > 0 and cosine < relative_threshold else 1.0
        effective = lexical * 0.3 if lexical >= 0.85 and cosine < 0.65 else lexical
        score = alpha * cosine + (1 - alpha) * effective * gate
        if cosine >= 0.7:
            score = max(score, alpha * cosine + 0.05)
        output[key] = (score, cosine, lexical)
    for key, lexical in normalized.items():
        if key not in output:
            output[key] = (0.25 * lexical, 0.0, lexical)
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--query', required=True)
    parser.add_argument('--expression', required=True)
    parser.add_argument('--weights', default='')
    parser.add_argument('--text-limit', type=int, default=10000)
    parser.add_argument('--output', required=True)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (root / arguments.output).resolve()
    if not output.is_relative_to(root / '.cache'):
        raise ValueError('Diagnostics must stay inside the E project cache')
    embeddings = np.load(root / '.cache/active-gpu-runtime-20260909/cpu-embeddings.npz')
    embedding = embeddings[arguments.query].reshape(-1)
    with read_snapshot(root / '.cache/retrieval-projection-8e7a31985bfd/owned.sqlite3') as connection:
        matrix_path, row_count = connection.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
        rows = connection.execute("SELECT a.id,a.file_name,v.row_index,d.source_id,COALESCE(json_extract(d.metadata_json,'$.is_primary'),1) FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 ORDER BY v.row_index").fetchall()
    matrix = np.memmap(matrix_path, dtype='<f4', mode='r', shape=(row_count, 512))
    raw_scores = np.asarray(matrix @ embedding)
    semantic = {row[3]: float(raw_scores[row[2]]) for row in rows}
    names = {row[3]: row[1] for row in rows}
    primary = {row[3] for row in rows if row[4]}
    weights = [float(value) for value in arguments.weights.split(',')] if arguments.weights else []
    weight_sql = ''.join(',' + str(value) for value in weights)
    with read_snapshot(root / '.cache/original-query-contract-20260909-readonly/library.db') as connection:
        statement = 'SELECT file_id,bm25(audio_files_fts' + weight_sql + ') AS score FROM audio_files_fts WHERE audio_files_fts MATCH ? ORDER BY score LIMIT ?'
        lexical = connection.execute(statement, (arguments.expression, arguments.text_limit)).fetchall()
    scores = fuse(semantic, lexical)
    ranked = sorted((key for key in scores if key in primary), key=lambda key: (-scores[key][0], key))
    report = {'status': 'diagnostic only; query expression and SQL weights require native verification',
              'query': arguments.query, 'expression': arguments.expression, 'weights': weights,
              'lexicalCount': len(lexical), 'semanticCount': len(semantic), 'primaryCount': len(primary),
              'atOrAbovePointTwo': sum(scores[key][0] >= 0.2 for key in ranked),
              'top': [{'sourceId': key, 'fileName': names[key], 'fused': scores[key][0],
                       'semantic': scores[key][1], 'text': scores[key][2]} for key in ranked[:50]]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({**report, 'top': report['top'][:13]}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

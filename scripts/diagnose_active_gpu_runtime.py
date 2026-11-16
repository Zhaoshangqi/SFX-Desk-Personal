import argparse
from collections import Counter
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil

import numpy as np
from tokenizers import Tokenizer

from compare_ort_text_runtime import ReferenceRuntime
from diagnose_retrieval_projection import read_snapshot


def checksum(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('backend', choices=['cpu', 'cuda'])
    parser.add_argument('--float32', action='store_true')
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = root / '.cache/active-gpu-runtime-20260909'
    output.mkdir(exist_ok=True)
    label = arguments.backend + ('-float32' if arguments.float32 else '')
    os.environ['CUDA_CACHE_DISABLE'] = '1'
    source = Path('C:/Users/zhaoshangqi/AppData/Local/SoundSeeker/gpu-runtime')
    dll_root = output / 'runtime'
    dll_root.mkdir(exist_ok=True)
    hashes = {}
    for name in sorted(path.name for path in source.glob('*.dll')):
        expected = checksum(source / name)
        target = dll_root / name
        if not target.exists():
            shutil.copyfile(source / name, target)
        if checksum(target) != expected:
            raise ValueError('Active runtime copy differs')
        hashes[name] = expected
    with os.add_dll_directory(str(dll_root)):
        cuda_libraries = []
        if arguments.backend == 'cuda':
            for name in ['cudart64_12.dll', 'cublasLt64_12.dll', 'cublas64_12.dll', 'cufft64_11.dll', 'cudnn64_9.dll']:
                cuda_libraries.append(ctypes.WinDLL(str(dll_root / name)))
        runtime = ReferenceRuntime(dll_root / 'onnxruntime.dll', root / '.cache/spider-native-text-20260909/onnxruntime_c_api.h',
                                   output / 'clap_text_f32_candidate.onnx' if arguments.float32 else root / 'models/onnx/quantized/clap_text_encoder_f16.onnx',
                                   cuda=arguments.backend == 'cuda', profile=output / label)
        tokenizer = Tokenizer.from_file(str(root / 'models/tokenizer/roberta-base/tokenizer.json'))
        tokenizer.enable_truncation(max_length=77)
        tokenizer.enable_padding(length=77, pad_id=1, pad_token='<pad>')
        with read_snapshot(root / '.cache/retrieval-projection-8e7a31985bfd/owned.sqlite3') as connection:
            matrix_path, row_count = connection.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
            rows = connection.execute("SELECT a.id,a.file_name,v.row_index,d.source_id FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 ORDER BY v.row_index").fetchall()
        matrix = np.memmap(matrix_path, dtype='<f4', mode='r', shape=(row_count, 512))
        positions = np.asarray([row[2] for row in rows])
        report = {'backend': arguments.backend, 'version': runtime.version, 'dllPath': runtime.loaded_dll,
                  'dllSha256': hashes, 'primaryCount': len(rows), 'cases': []}
        embeddings = {}
        try:
            for query in ['The spiders fire', 'The spiders fire.', 'armor',
                          'The sound of cross-flash with clothes when the main player in the FPS game is working on the iron plate.',
                          'laser gun firing', 'robot voice', 'Dogs barking far away.']:
                encoding = tokenizer.encode(query)
                identifiers = np.asarray([encoding.ids], dtype=np.int64)
                mask = np.asarray([encoding.attention_mask], dtype=np.int64)
                embedding = runtime.embed(identifiers, mask)
                embedding /= np.linalg.norm(embedding)
                assert np.isfinite(embedding).all()
                embeddings[query] = embedding
                scores = np.asarray(matrix @ embedding)[positions]
                order = np.argsort(-scores, kind='stable')
                case = {'query': query, 'ids': encoding.ids, 'mask': encoding.attention_mask,
                        'top': [{'sourceId': rows[index][3], 'fileName': rows[index][1], 'cosine': float(scores[index])} for index in order[:50]]}
                report['cases'].append(case)
                print(json.dumps({'backend': arguments.backend, 'version': runtime.version, 'query': query, 'top': case['top'][:3]}, ensure_ascii=False), flush=True)
        finally:
            runtime.close()
        profiles = sorted(output.glob(label + '_*.json'), key=lambda path: path.stat().st_mtime_ns)
        if profiles:
            events = json.loads(profiles[-1].read_text(encoding='utf-8'))
            report['profile'] = str(profiles[-1])
            report['providerNodeExecutions'] = dict(Counter(event.get('args', {}).get('provider') for event in events if event.get('args', {}).get('provider')))
        np.savez(output / (label + '-embeddings.npz'), **embeddings)
        (output / (label + '.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'providerNodeExecutions': report.get('providerNodeExecutions'), 'report': str(output / (label + '.json'))}), flush=True)


if __name__ == '__main__':
    main()

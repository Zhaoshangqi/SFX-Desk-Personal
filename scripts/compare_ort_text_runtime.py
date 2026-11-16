import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import re
import sqlite3

import numpy as np
from tokenizers import Tokenizer


class ReferenceRuntime:
    def __init__(self, dll, header, model, *, cuda=False, profile=None):
        self.library = ctypes.WinDLL(str(dll))
        module_path = ctypes.create_unicode_buffer(32768)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        module_name = kernel.GetModuleFileNameW
        module_name.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
        module_name.restype = ctypes.c_uint32
        if not module_name(self.library._handle, module_path, len(module_path)):
            raise ctypes.WinError(ctypes.get_last_error())
        if Path(module_path.value).resolve() != dll.resolve():
            raise ValueError('Unexpected inference DLL loaded')
        self.loaded_dll = module_path.value
        self.library.OrtGetApiBase.restype = ctypes.POINTER(ctypes.c_void_p)
        base = self.library.OrtGetApiBase()
        self.version = ctypes.WINFUNCTYPE(ctypes.c_char_p)(base[1])().decode()
        pointer = ctypes.WINFUNCTYPE(ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32)(base[0])(24)
        if not pointer:
            raise RuntimeError('Reference library does not support API24')
        body = header.read_text(encoding='utf-8').split('struct OrtApi {', 1)[1]
        body = re.sub(r'/\*.*?\*/|//[^\n]*', '', body, flags=re.S)
        names = [match[1] or ('Release' + match[2] if match[2] else match[3]) for match in re.finditer(r'ORT_API2_STATUS\(\s*(\w+)|ORT_CLASS_RELEASE\(\s*(\w+)|\(ORT_API_CALL\*\s*(\w+)\)', body)]
        expected = {3: 'CreateEnv', 7: 'CreateSession', 9: 'Run', 49: 'CreateTensorWithDataAsOrtValue', 69: 'CreateCpuMemoryInfo', 100: 'ReleaseSessionOptions'}
        if any(names[index] != name for index, name in expected.items()):
            raise ValueError('Unexpected C API layout')
        self.pointer = pointer
        self.slots = {name: index for index, name in enumerate(names)}
        self.objects = []
        self.environment = self.create('CreateEnv', 'ReleaseEnv', [ctypes.c_int, ctypes.c_char_p], 3, b'sfx-isolated-reference')
        self.check(self.function('DisableTelemetryEvents', [ctypes.c_void_p])(self.environment))
        options = self.create('CreateSessionOptions', 'ReleaseSessionOptions', [])
        self.check(self.function('SetIntraOpNumThreads', [ctypes.c_void_p, ctypes.c_int])(options, 1))
        self.check(self.function('SetSessionGraphOptimizationLevel', [ctypes.c_void_p, ctypes.c_int])(options, 99))
        self.check(self.function('DisableMemPattern', [ctypes.c_void_p])(options))
        self.check(self.function('DisableCpuMemArena', [ctypes.c_void_p])(options))
        if profile is not None:
            self.check(self.function('EnableProfiling', [ctypes.c_void_p, ctypes.c_wchar_p])(options, str(profile)))
        if cuda:
            cuda_options = self.create('CreateCUDAProviderOptions', 'ReleaseCUDAProviderOptions', [])
            keys = (ctypes.c_char_p * 1)(b'device_id')
            values = (ctypes.c_char_p * 1)(b'0')
            self.check(self.function('UpdateCUDAProviderOptions', [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t])(cuda_options, keys, values, 1))
            self.check(self.function('SessionOptionsAppendExecutionProvider_CUDA_V2', [ctypes.c_void_p, ctypes.c_void_p])(options, cuda_options))
        self.session = self.create('CreateSession', 'ReleaseSession', [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p], self.environment, str(model), options)
        self.memory = self.create('CreateCpuMemoryInfo', 'ReleaseMemoryInfo', [ctypes.c_int, ctypes.c_int], 1, 0)

    def function(self, name, arguments, result=ctypes.c_void_p):
        return ctypes.WINFUNCTYPE(result, *arguments)(self.pointer[self.slots[name]])

    def check(self, status):
        if status:
            message = self.function('GetErrorMessage', [ctypes.c_void_p], ctypes.c_char_p)(status).decode('utf-8', errors='replace')
            self.function('ReleaseStatus', [ctypes.c_void_p], None)(status)
            raise RuntimeError(message)

    def create(self, name, release, arguments, *values):
        result = ctypes.c_void_p()
        self.check(self.function(name, arguments + [ctypes.POINTER(ctypes.c_void_p)])(*values, ctypes.byref(result)))
        self.objects.append((release, result))
        return result

    def embed(self, identifiers, mask):
        local_values = []
        output = (ctypes.c_void_p * 1)()
        try:
            for array in (identifiers, mask):
                value = ctypes.c_void_p()
                shape = (ctypes.c_int64 * 2)(1, 77)
                self.check(self.function('CreateTensorWithDataAsOrtValue', [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int64), ctypes.c_size_t, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)])(self.memory, array.ctypes.data, array.nbytes, shape, 2, 7, ctypes.byref(value)))
                local_values.append(value)
            values = (ctypes.c_void_p * 2)(*[value.value for value in local_values])
            names = (ctypes.c_char_p * 2)(b'input_ids', b'attention_mask')
            output_names = (ctypes.c_char_p * 1)(b'text_embedding')
            self.check(self.function('Run', [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t, ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)])(self.session, None, names, values, 2, output_names, 1, output))
            shape_info = ctypes.c_void_p()
            self.check(self.function('GetTensorTypeAndShape', [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)])(output[0], ctypes.byref(shape_info)))
            try:
                count = ctypes.c_size_t()
                dtype = ctypes.c_int()
                self.check(self.function('GetTensorShapeElementCount', [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)])(shape_info, ctypes.byref(count)))
                self.check(self.function('GetTensorElementType', [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)])(shape_info, ctypes.byref(dtype)))
                if count.value != 512 or dtype.value != 1:
                    raise ValueError('Unexpected text embedding tensor')
            finally:
                self.function('ReleaseTensorTypeAndShapeInfo', [ctypes.c_void_p], None)(shape_info)
            data = ctypes.c_void_p()
            self.check(self.function('GetTensorMutableData', [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)])(output[0], ctypes.byref(data)))
            return np.ctypeslib.as_array(ctypes.cast(data, ctypes.POINTER(ctypes.c_float)), shape=(512,)).copy()
        finally:
            for value in [*local_values, output[0]]:
                if value:
                    self.function('ReleaseValue', [ctypes.c_void_p], None)(value)

    def close(self):
        for release, value in reversed(self.objects):
            self.function(release, [ctypes.c_void_p], None)(value)
        self.objects.clear()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('backend', choices=['reference', 'product'])
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = root / '.cache/spider-native-text-20260909'
    model = root / 'models/onnx/quantized/clap_text_encoder_f16.onnx'
    tokenizer = Tokenizer.from_file(str(root / 'models/tokenizer/roberta-base/tokenizer.json'))
    tokenizer.enable_truncation(max_length=77)
    tokenizer.enable_padding(length=77, pad_id=1, pad_token='<pad>')
    if arguments.backend == 'reference':
        dll = output / 'onnxruntime.dll'
        source = Path('D:/soundseeker/onnxruntime.dll')
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if dll.exists() and hashlib.sha256(dll.read_bytes()).hexdigest() != digest:
            raise ValueError('Runtime copy mismatch')
        if not dll.exists():
            with dll.open('xb') as stream:
                stream.write(data)
        runtime = ReferenceRuntime(dll, output / 'onnxruntime_c_api.h', model)
        version = runtime.version
    else:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.log_severity_level = 3
        options.enable_mem_pattern = False
        options.enable_cpu_mem_arena = False
        runtime = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
        version = ort.__version__
        digest = None
    snapshot = root / '.cache/retrieval-projection-8e7a31985bfd/owned.sqlite3'
    with sqlite3.connect(snapshot.as_uri() + '?mode=ro&immutable=1', uri=True) as connection:
        matrix_path, row_count = connection.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
        rows = connection.execute("SELECT a.id,a.file_name,v.row_index FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 ORDER BY v.row_index").fetchall()
    matrix = np.memmap(matrix_path, dtype='<f4', mode='r', shape=(row_count, 512))
    positions = np.asarray([row[2] for row in rows])
    queries = ['The spiders fire.', 'armor', 'The sound of cross-flash with clothes when the main player in the FPS game is working on the iron plate.', 'laser gun firing', 'robot voice', 'Dogs barking far away.']
    report = {'backend': arguments.backend, 'version': version, 'runtimeSha256': digest, 'referenceDllPath': runtime.loaded_dll if arguments.backend == 'reference' else None, 'modelSha256': hashlib.sha256(model.read_bytes()).hexdigest(), 'primaryCount': len(rows), 'cases': [], 'originalAppExecuted': False, 'originalAudioAccessed': False}
    vectors = {}
    try:
        for query in queries:
            encoding = tokenizer.encode(query)
            identifiers = np.asarray([encoding.ids], dtype=np.int64)
            mask = np.asarray([encoding.attention_mask], dtype=np.int64)
            if arguments.backend == 'reference':
                embedding = runtime.embed(identifiers, mask)
            else:
                embedding = runtime.run(['text_embedding'], {'input_ids': identifiers, 'attention_mask': mask})[0][0]
            if not np.isfinite(embedding).all() or np.linalg.norm(embedding) == 0:
                raise ValueError('Invalid embedding')
            embedding = embedding / np.linalg.norm(embedding)
            vectors[query] = embedding
            scores = np.asarray(matrix @ embedding)[positions]
            order = np.argsort(-scores, kind='stable')[:12]
            case = {'query': query, 'ids': encoding.ids, 'mask': encoding.attention_mask, 'top': [{'id': rows[index][0], 'fileName': rows[index][1], 'score': float(scores[index])} for index in order]}
            report['cases'].append(case)
            print(json.dumps({'version': version, 'query': query, 'top': case['top'][:3]}, ensure_ascii=False), flush=True)
    finally:
        if arguments.backend == 'reference':
            runtime.close()
    np.savez(output / f'{arguments.backend}-embeddings.npz', **vectors)
    destination = output / f'{arguments.backend}-runtime.json'
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(str(destination), flush=True)


if __name__ == '__main__':
    main()

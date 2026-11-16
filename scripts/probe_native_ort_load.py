import ctypes
from concurrent.futures import ThreadPoolExecutor
import faulthandler
import json
from pathlib import Path
import re
import time
import uuid

import onnxruntime as ort


faulthandler.enable()
root = Path(__file__).resolve().parents[1]
header = (root / '.cache/onnxruntime_c_api_1_23_2.h').read_text(encoding='utf8')
header = re.sub(r'/\*.*?\*/|//[^\n]*', '', header, flags=re.S)
body = header.split('struct OrtApi {', 1)[1].split('\n};', 1)[0]
names = []
for match in re.finditer(r'ORT_API2_STATUS\(\s*(\w+)|ORT_API_CALL\s*\*\s*(\w+)|ORT_CLASS_RELEASE\(\s*(\w+)', body):
    names.append(match[1] or match[2] or 'Release' + match[3])
assert names[:8] == ['CreateStatus', 'GetErrorCode', 'GetErrorMessage', 'CreateEnv', 'CreateEnvWithCustomLogger', 'EnableTelemetryEvents', 'DisableTelemetryEvents', 'CreateSession'], names[:8]
pointer = ctypes.c_void_p
output_pointer = ctypes.POINTER(pointer)
dll = ctypes.WinDLL(str(Path(ort.__file__).parent / 'capi/onnxruntime.dll'))
dll.OrtGetApiBase.restype = ctypes.POINTER(pointer)
base = dll.OrtGetApiBase()
version = ctypes.WINFUNCTYPE(ctypes.c_char_p)(base[1])().decode()
assert version == ort.__version__ == '1.23.2'
table = ctypes.cast(ctypes.WINFUNCTYPE(pointer, ctypes.c_uint32)(base[0])(23), ctypes.POINTER(pointer))


def function(name, result, *arguments):
    return ctypes.WINFUNCTYPE(result, *arguments)(table[names.index(name)])


message = function('GetErrorMessage', ctypes.c_char_p, pointer)
release_status = function('ReleaseStatus', None, pointer)
release_session = function('ReleaseSession', None, pointer)
release_options = function('ReleaseSessionOptions', None, pointer)
release_env = function('ReleaseEnv', None, pointer)


def checked(name, arguments, *values):
    status = function(name, pointer, *arguments)(*values)
    if status:
        text = message(status).decode('utf8', errors='replace')
        release_status(status)
        raise RuntimeError(name + ': ' + text)


environment = pointer()
checked('CreateEnv', (ctypes.c_int, ctypes.c_char_p, output_pointer), 3, b'load-probe', ctypes.byref(environment))
models = root / 'portable-candidates/prepared-cold-20260923-v25/SFX Desk Personal/resources/models'
paths = [models / name for name in ('translation/encoder.prepared.ort', 'translation/decoder.prepared.ort', 'onnx/quantized/clap_text_encoder_f16.prepared.ort')]


def load(path):
    started = time.perf_counter()
    options, session = pointer(), pointer()
    checked('CreateSessionOptions', (output_pointer,), ctypes.byref(options))
    try:
        checked('SetIntraOpNumThreads', (pointer, ctypes.c_int), options, 4)
        checked('SetSessionGraphOptimizationLevel', (pointer, ctypes.c_int), options, 0)
        checked('CreateSession', (pointer, ctypes.c_wchar_p, pointer, output_pointer), environment, str(path), options, ctypes.byref(session))
        return session, (time.perf_counter()-started)*1000
    finally:
        release_options(options)


report = dict(version=version, boundary='C API session load experiment only; no inference parity or release enablement.', modes={})
try:
    for mode in ('serial', 'parallel'):
        started = time.perf_counter()
        if mode == 'serial':
            sessions = list(map(load, paths))
        else:
            with ThreadPoolExecutor(max_workers=3) as pool:
                sessions = list(pool.map(load, paths))
        report['modes'][mode] = dict(totalMs=(time.perf_counter()-started)*1000, sessionsMs=[item[1] for item in sessions])
        for session, elapsed in sessions:
            release_session(session)
finally:
    release_env(environment)
directory = root / '.cache' / ('native-ort-load-' + uuid.uuid4().hex[:8])
directory.mkdir()
(directory / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
print(json.dumps(report), flush=True)
print(directory, flush=True)

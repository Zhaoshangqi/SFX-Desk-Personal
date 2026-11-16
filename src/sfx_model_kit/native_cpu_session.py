import ctypes
import mmap
from pathlib import Path
import threading

import numpy as np
import onnxruntime as ort


POINTER = ctypes.c_void_p
OUT = ctypes.POINTER(POINTER)
SIZE = ctypes.c_size_t
INT = ctypes.c_int
TEXT = ctypes.c_char_p
INT64 = ctypes.c_int64
SPECS = {
    'GetErrorMessage': (2, TEXT, (POINTER,)),
    'CreateEnv': (3, POINTER, (INT, TEXT, OUT)),
    'CreateSession': (7, POINTER, (POINTER, ctypes.c_wchar_p, POINTER, OUT)),
    'CreateSessionFromArray': (8, POINTER, (POINTER, POINTER, SIZE, POINTER, OUT)),
    'Run': (9, POINTER, (POINTER, POINTER, ctypes.POINTER(TEXT), OUT, SIZE, ctypes.POINTER(TEXT), SIZE, OUT)),
    'CreateSessionOptions': (10, POINTER, (OUT,)),
    'SetSessionLogSeverityLevel': (22, POINTER, (POINTER, INT)),
    'SetSessionGraphOptimizationLevel': (23, POINTER, (POINTER, INT)),
    'SetIntraOpNumThreads': (24, POINTER, (POINTER, INT)),
    'SetInterOpNumThreads': (25, POINTER, (POINTER, INT)),
    'SessionGetOutputCount': (31, POINTER, (POINTER, ctypes.POINTER(SIZE))),
    'SessionGetOutputName': (37, POINTER, (POINTER, SIZE, POINTER, OUT)),
    'CreateTensorWithDataAsOrtValue': (49, POINTER, (POINTER, POINTER, SIZE, ctypes.POINTER(INT64), SIZE, INT, OUT)),
    'GetTensorMutableData': (51, POINTER, (POINTER, OUT)),
    'GetTensorElementType': (60, POINTER, (POINTER, ctypes.POINTER(INT))),
    'GetDimensionsCount': (61, POINTER, (POINTER, ctypes.POINTER(SIZE))),
    'GetDimensions': (62, POINTER, (POINTER, ctypes.POINTER(INT64), SIZE)),
    'GetTensorShapeElementCount': (64, POINTER, (POINTER, ctypes.POINTER(SIZE))),
    'GetTensorTypeAndShape': (65, POINTER, (POINTER, OUT)),
    'CreateCpuMemoryInfo': (69, POINTER, (INT, INT, OUT)),
    'AllocatorFree': (76, POINTER, (POINTER, POINTER)),
    'GetAllocatorWithDefaultOptions': (78, POINTER, (OUT,)),
    'ReleaseEnv': (92, None, (POINTER,)),
    'ReleaseStatus': (93, None, (POINTER,)),
    'ReleaseMemoryInfo': (94, None, (POINTER,)),
    'ReleaseSession': (95, None, (POINTER,)),
    'ReleaseValue': (96, None, (POINTER,)),
    'ReleaseTensorTypeAndShapeInfo': (99, None, (POINTER,)),
    'ReleaseSessionOptions': (100, None, (POINTER,)),
    'AddSessionConfigEntry': (130, POINTER, (POINTER, TEXT, TEXT)),
}
DTYPES = {1: np.dtype('float32'), 6: np.dtype('int32'), 7: np.dtype('int64'), 10: np.dtype('float16'), 11: np.dtype('float64')}


class NativeCpuSession:
    def __init__(self, path, options, *, mapped=False):
        self._lock = threading.Lock()
        self._model_mapping = None
        self._model_buffer = None
        self._session, self._environment, self._memory = POINTER(), POINTER(), POINTER()
        self._functions = {}
        if ort.__version__ != '1.23.2' or not hasattr(ctypes, 'WinDLL'):
            raise RuntimeError('Native CPU bridge requires verified Windows ORT 1.23.2')
        if options.execution_mode != ort.ExecutionMode.ORT_SEQUENTIAL:
            raise ValueError('Native CPU bridge requires sequential execution')
        self._dll = ctypes.WinDLL(str(Path(ort.__file__).parent / 'capi/onnxruntime.dll'))
        self._dll.OrtGetApiBase.restype = ctypes.POINTER(POINTER)
        base = self._dll.OrtGetApiBase()
        version = ctypes.WINFUNCTYPE(TEXT)(base[1])().decode()
        if version != ort.__version__:
            raise RuntimeError('Native CPU library version mismatch')
        table = ctypes.cast(ctypes.WINFUNCTYPE(POINTER, ctypes.c_uint32)(base[0])(23), ctypes.POINTER(POINTER))
        if not table:
            raise RuntimeError('Native CPU API unavailable')
        for name, (index, result, arguments) in SPECS.items():
            self._functions[name] = ctypes.WINFUNCTYPE(result, *arguments)(table[index])
        native_options = POINTER()
        severity = options.log_severity_level
        if severity < 0:
            severity = 3
        try:
            self._call('CreateEnv', severity, b'sfx-cpu', ctypes.byref(self._environment))
            self._call('CreateSessionOptions', ctypes.byref(native_options))
            self._call('SetIntraOpNumThreads', native_options, options.intra_op_num_threads)
            self._call('SetInterOpNumThreads', native_options, options.inter_op_num_threads)
            self._call('SetSessionLogSeverityLevel', native_options, severity)
            self._call('SetSessionGraphOptimizationLevel', native_options, int(options.graph_optimization_level))
            if mapped:
                if Path(path).suffix != '.ort':
                    raise ValueError('Mapped CPU session requires an ORT artifact')
                with Path(path).open('rb') as stream:
                    self._model_mapping = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_COPY)
                self._model_buffer = (ctypes.c_ubyte * len(self._model_mapping)).from_buffer(self._model_mapping)
                self._call('AddSessionConfigEntry', native_options, b'session.use_ort_model_bytes_directly', b'1')
                self._call('AddSessionConfigEntry', native_options, b'session.use_ort_model_bytes_for_initializers', b'1')
                self._call('CreateSessionFromArray', self._environment, ctypes.addressof(self._model_buffer),
                           len(self._model_mapping), native_options, ctypes.byref(self._session))
            else:
                self._call('CreateSession', self._environment, str(Path(path)), native_options, ctypes.byref(self._session))
            self._call('CreateCpuMemoryInfo', 1, 0, ctypes.byref(self._memory))
            count, allocator = SIZE(), POINTER()
            self._call('SessionGetOutputCount', self._session, ctypes.byref(count))
            self._call('GetAllocatorWithDefaultOptions', ctypes.byref(allocator))
            self._outputs = []
            for index in range(count.value):
                name = POINTER()
                self._call('SessionGetOutputName', self._session, index, allocator, ctypes.byref(name))
                try:
                    self._outputs.append(ctypes.string_at(name).decode('utf8'))
                finally:
                    self._call('AllocatorFree', allocator, name)
        except BaseException:
            self.close()
            raise
        finally:
            if native_options:
                self._functions['ReleaseSessionOptions'](native_options)

    def _call(self, name, *arguments):
        status = self._functions[name](*arguments)
        if status:
            try:
                message = self._functions['GetErrorMessage'](status).decode('utf8', errors='replace')
            finally:
                self._functions['ReleaseStatus'](status)
            raise RuntimeError(name + ': ' + message)

    def get_providers(self):
        return ['CPUExecutionProvider']

    def _copy_output(self, value):
        info = POINTER()
        self._call('GetTensorTypeAndShape', value, ctypes.byref(info))
        try:
            kind, dimensions, count, address = INT(), SIZE(), SIZE(), POINTER()
            self._call('GetTensorElementType', info, ctypes.byref(kind))
            if kind.value not in DTYPES:
                raise ValueError('Unsupported native output dtype')
            self._call('GetDimensionsCount', info, ctypes.byref(dimensions))
            shape = (INT64 * dimensions.value)()
            self._call('GetDimensions', info, shape, dimensions.value)
            self._call('GetTensorShapeElementCount', info, ctypes.byref(count))
            self._call('GetTensorMutableData', value, ctypes.byref(address))
            dtype = DTYPES[kind.value]
            if count.value == 0:
                return np.empty(tuple(shape), dtype=dtype)
            buffer = (ctypes.c_ubyte * (count.value * dtype.itemsize)).from_address(address.value)
            return np.frombuffer(buffer, dtype=dtype).reshape(tuple(shape)).copy()
        finally:
            self._functions['ReleaseTensorTypeAndShapeInfo'](info)

    def run(self, output_names, inputs):
        with self._lock:
            if not self._session:
                raise RuntimeError('Native CPU session closed')
            output_names = self._outputs if output_names is None else output_names
            names = list(inputs)
            arrays = [np.ascontiguousarray(inputs[name]) for name in names]
            input_values = (POINTER * len(names))()
            output_values = (POINTER * len(output_names))()
            try:
                for index, array in enumerate(arrays):
                    kind = next((key for key, dtype in DTYPES.items() if array.dtype == dtype), None)
                    if kind is None:
                        raise ValueError('Unsupported native input dtype')
                    shape = (INT64 * array.ndim)(*array.shape)
                    value = POINTER()
                    self._call('CreateTensorWithDataAsOrtValue', self._memory, array.ctypes.data, array.nbytes, shape, array.ndim, kind, ctypes.byref(value))
                    input_values[index] = value
                encoded_inputs = (TEXT * len(names))(*(name.encode('utf8') for name in names))
                encoded_outputs = (TEXT * len(output_names))(*(name.encode('utf8') for name in output_names))
                self._call('Run', self._session, None, encoded_inputs, input_values, len(names), encoded_outputs, len(output_names), output_values)
                return [self._copy_output(value) for value in output_values]
            finally:
                for value in (*input_values, *output_values):
                    if value:
                        self._functions['ReleaseValue'](value)

    def close(self):
        with self._lock:
            for attribute, release in (('_session', 'ReleaseSession'), ('_memory', 'ReleaseMemoryInfo'), ('_environment', 'ReleaseEnv')):
                value = getattr(self, attribute)
                if value:
                    self._functions[release](value)
                    setattr(self, attribute, POINTER())
            self._model_buffer = None
            if self._model_mapping is not None:
                self._model_mapping.close()
                self._model_mapping = None

    def __del__(self):
        if hasattr(self, '_lock'):
            self.close()

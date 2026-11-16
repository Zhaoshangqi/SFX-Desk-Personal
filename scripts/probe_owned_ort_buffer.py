import ctypes
import mmap
from pathlib import Path
import re

from sfx_model_kit import native_cpu_session as native


header = (Path(__file__).resolve().parents[1] / '.cache/onnxruntime_c_api_1_23_2.h').read_text(encoding='utf8')
header = re.sub(r'/\*.*?\*/|//[^\n]*', '', header, flags=re.S)
body = header.split('struct OrtApi {', 1)[1].split('\n};', 1)[0]
names = [match[1] or match[2] or 'Release' + match[3] for match in re.finditer(
    r'ORT_API2_STATUS\(\s*(\w+)|ORT_API_CALL\s*\*\s*(\w+)|ORT_CLASS_RELEASE\(\s*(\w+)', body)]
native.SPECS['CreateSessionFromArray'] = (names.index('CreateSessionFromArray'), native.POINTER,
    (native.POINTER, native.POINTER, native.SIZE, native.POINTER, native.OUT))
native.SPECS['AddSessionConfigEntry'] = (names.index('AddSessionConfigEntry'), native.POINTER,
    (native.POINTER, native.TEXT, native.TEXT))


class OwnedBufferSession(native.NativeCpuSession):
    def __init__(self, path, options):
        self._mapping = None
        self._buffer = None
        super().__init__(path, options)

    def _call(self, name, *values):
        if name == 'CreateSession':
            environment, path, options, output = values
            with Path(path).open('rb') as stream:
                self._mapping = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_COPY)
            self._buffer = (ctypes.c_ubyte * len(self._mapping)).from_buffer(self._mapping)
            super()._call('AddSessionConfigEntry', options, b'session.use_ort_model_bytes_directly', b'1')
            super()._call('AddSessionConfigEntry', options, b'session.use_ort_model_bytes_for_initializers', b'1')
            return super()._call('CreateSessionFromArray', environment, ctypes.addressof(self._buffer), len(self._mapping), options, output)
        return super()._call(name, *values)

    def close(self):
        super().close()
        self._buffer = None
        if self._mapping is not None:
            self._mapping.close()
            self._mapping = None

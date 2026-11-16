import ctypes
from functools import lru_cache
import math
from pathlib import Path
import sys

import numpy as np


def _scalar(values):
    return np.fromiter(map(math.exp, values.tolist()), dtype=np.float64, count=values.size)


@lru_cache(maxsize=1)
def _native():
    if sys.platform != 'win32':
        return None
    root = Path(sys._MEIPASS) / 'exact-math' if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2] / '.cache/native-math'
    try:
        library = ctypes.CDLL(str(root / 'sfx_exact_math.dll'))
        function = library.sfx_exp_f32_f64
        function.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t]
        function.restype = ctypes.c_int
        values = np.r_[np.linspace(-800, 0, 4097, dtype=np.float32), np.float32(-np.inf)]
        output = np.empty(values.size, dtype=np.float64)
        if function(values.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), output.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), values.size) != 0:
            return None
        if output.tobytes() != _scalar(values).tobytes():
            return None
        return function
    except (OSError, AttributeError):
        return None


def available():
    return _native() is not None


def exp_terms(values):
    values = np.ascontiguousarray(values, dtype=np.float32)
    function = _native()
    if function is None or values.ndim != 1 or not np.all(values <= 0):
        return _scalar(values)
    output = np.empty(values.size, dtype=np.float64)
    status = function(values.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), output.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), values.size)
    return output if status == 0 else _scalar(values)

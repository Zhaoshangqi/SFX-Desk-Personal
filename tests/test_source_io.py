import os
import threading
import time

import pytest

from sfx_model_kit.source_io import SourceIOPool


def test_persistent_source_io_reuses_child_and_reads_complete_metadata(tmp_path):
    import numpy as np
    import soundfile as sf
    path = tmp_path / 'real.wav'
    sf.write(path, np.zeros(4800), 48000)
    with SourceIOPool(timeout=10) as pool:
        first = pool.request('stat', {'path': str(path)})
        second = pool.request('stat', {'path': str(path)})
        assert first == second
        assert len(pool.clients) == 1
        pid = next(iter(pool.clients.values())).process.pid
        result = pool.request('prepare', {'path': str(path), 'libraryId': 'test', 'snapshot': [None, None]})
        assert result['technical']['duration_ms'] == 100
        assert result['before'] == first[:2]
        assert next(iter(pool.clients.values())).process.pid == pid


def test_source_error_does_not_poison_following_request(tmp_path):
    with SourceIOPool(timeout=10) as pool:
        with pytest.raises(FileNotFoundError):
            pool.request('stat', {'path': str(tmp_path / 'missing')})
        assert pool.request('scandir', {'path': str(tmp_path)}) == []


@pytest.mark.parametrize('channels', [1, 2, 6])
def test_persistent_decode_is_bit_exact_and_keeps_same_process(tmp_path, channels):
    import numpy as np
    import soundfile as sf
    from sfx_model_kit.audio import mix_audio_mono
    original = np.random.default_rng(7).normal(size=(10003, channels)).astype(np.float32)
    path = tmp_path / 'source.wav'
    sf.write(path, original, 48000, subtype='FLOAT')
    with SourceIOPool(timeout=10) as pool:
        first, rate = pool.decode(path, lambda: None)
        pid = next(iter(pool.clients.values())).process.pid
        second, second_rate = pool.decode(path, lambda: None)
        assert next(iter(pool.clients.values())).process.pid == pid
        assert rate == second_rate == 48000
        np.testing.assert_array_equal(first.view(np.uint32), mix_audio_mono(original).view(np.uint32))
        np.testing.assert_array_equal(first.view(np.uint32), second.view(np.uint32))


def test_cancelled_native_operation_kills_helper_without_waiting(tmp_path):
    import sys
    from unittest.mock import patch
    cancelled = threading.Event()
    timer = threading.Timer(.3, cancelled.set)
    def checkpoint():
        if cancelled.is_set():
            raise InterruptedError('cancelled')
    command = [sys.executable, '-B', '-c', 'import time;time.sleep(60)']
    pool = SourceIOPool(timeout=10)
    timer.start()
    started = time.monotonic()
    try:
        with patch('sfx_model_kit.source_io.isolated_command', return_value=command):
            with pytest.raises(InterruptedError, match='cancelled'):
                pool.request('stat', {'path': str(tmp_path)}, check_cancel=checkpoint)
        assert time.monotonic() - started < 5
        assert next(iter(pool.clients.values())).process.poll() is not None
    finally:
        timer.cancel()
        pool.close()


def test_timeout_is_explicit_and_reaps_child(tmp_path):
    import sys
    from unittest.mock import patch
    pool = SourceIOPool(timeout=.2)
    try:
        with patch('sfx_model_kit.source_io.isolated_command', return_value=[sys.executable, '-B', '-c', 'import time;time.sleep(60)']):
            with pytest.raises(TimeoutError):
                pool.request('stat', {'path': str(tmp_path)})
        assert next(iter(pool.clients.values())).process.poll() is not None
    finally:
        pool.close()


@pytest.mark.skipif(os.name != 'nt', reason='Windows Job Object process tree contract')
def test_cancelling_helper_also_stops_its_decode_subprocess(tmp_path):
    import ctypes
    import sys
    from unittest.mock import patch
    pid_file = tmp_path / 'owned-child.pid'
    program = ('import subprocess,sys,time;from pathlib import Path;'
               'child=subprocess.Popen([sys.executable,"-B","-c","import time;time.sleep(60)"]);'
               'Path(sys.argv[1]).write_text(str(child.pid));time.sleep(60)')
    pool = SourceIOPool(timeout=.8)
    try:
        with patch('sfx_model_kit.source_io.isolated_command', return_value=[sys.executable, '-B', '-c', program, str(pid_file)]):
            with pytest.raises(TimeoutError):
                pool.request('stat', {'path': str(tmp_path)})
        assert pid_file.is_file()
        child_pid = int(pid_file.read_text())
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, child_pid)
        if handle:
            try:
                status = ctypes.c_ulong()
                assert kernel.GetExitCodeProcess(handle, ctypes.byref(status))
                assert status.value != 259
            finally:
                kernel.CloseHandle(handle)
    finally:
        pool.close()

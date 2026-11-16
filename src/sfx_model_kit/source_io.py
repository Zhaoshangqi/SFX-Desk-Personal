import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from .isolated_process import isolated_command
from .process_tree import ProcessTree


MAX_MESSAGE_BYTES = 8 * 1024 * 1024


def network_path(path):
    anchor = Path(path).anchor
    if anchor.startswith(('\\\\', '//')):
        return True
    if os.name == 'nt' and anchor:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(anchor) == 4
    return False


def _operation(method, arguments):
    path = Path(arguments['path'])
    if method == 'stat':
        stat = path.stat()
        return [stat.st_size, stat.st_mtime_ns, stat.st_mode]
    if method == 'scandir':
        with os.scandir(path) as entries:
            return [[entry.name, entry.is_dir(follow_symlinks=False), entry.is_symlink()] for entry in entries]
    if method == 'prepare':
        from .scan_metadata import prepare_file
        from .embedded_metadata import extract_metadata
        result = prepare_file(None, arguments['libraryId'], path, extract_metadata, lambda: None,
                              existing_snapshot=arguments['snapshot'])
        result['path'] = str(result['path'])
        return result
    if method == 'decode':
        from .audio import _read_soundfile_mono
        return _read_soundfile_mono(path)
    if method == 'audio_info':
        import soundfile as sf
        info = sf.info(path)
        return {'duration': info.duration, 'frames': info.frames, 'channels': info.channels}
    raise ValueError('Unknown source operation')


def serve(unused):
    for line in sys.stdin.buffer:
        if len(line) > MAX_MESSAGE_BYTES:
            raise ValueError('Source request exceeds size limit')
        try:
            request = json.loads(line)
            value = _operation(request['method'], request['arguments'])
            if request['method'] == 'decode':
                mono, rate = value
                header = json.dumps({'binaryBytes': mono.nbytes, 'sampleRate': rate}).encode('utf8') + b'\n'
                sys.stdout.buffer.write(header)
                sys.stdout.buffer.write(memoryview(mono).cast('B'))
                sys.stdout.buffer.flush()
                continue
            result = {'result': value}
        except Exception as error:
            result = {'error': {'type': type(error).__name__, 'message': str(error)[:2048],
                                'errno': getattr(error, 'errno', None)}}
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False).encode('utf8') + b'\n'
        if len(encoded) > MAX_MESSAGE_BYTES:
            encoded = b'{"error":{"type":"ValueError","message":"Source response exceeds size limit"}}\n'
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.flush()


class _Client:
    def __init__(self):
        self.process = subprocess.Popen(isolated_command('sfx_model_kit.source_io', 'serve', {}),
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            self.tree = ProcessTree(self.process)
        except BaseException:
            self.process.kill()
            self.process.wait(timeout=5)
            self.process.stdin.close()
            self.process.stdout.close()
            raise
        self.responses = queue.Queue(maxsize=2)
        self.lock = threading.Lock()
        self.reader = threading.Thread(target=self._read, name='sfx-source-responses', daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_MESSAGE_BYTES + 1)
                if not line:
                    raise RuntimeError('Source helper exited before responding')
                if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b'\n'):
                    raise ValueError('Invalid source response size')
                result = json.loads(line)
                if 'binaryBytes' in result:
                    size = result['binaryBytes']
                    if type(size) is not int or not 0 < size <= 512 * 1024 * 1024 or size % 4:
                        raise ValueError('Invalid source audio size')
                    samples = bytearray(size)
                    target = memoryview(samples)
                    offset = 0
                    while offset < size:
                        count = self.process.stdout.readinto(target[offset:])
                        if not count:
                            raise ValueError('Incomplete source audio; no partial result used')
                        offset += count
                    result = {'result': (samples, result['sampleRate'])}
                self.responses.put_nowait(result)
        except Exception as error:
            try:
                self.responses.put_nowait(error)
            except queue.Full:
                pass

    def close(self):
        self.tree.close()
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=5)
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()
        while True:
            try:
                self.responses.get_nowait()
            except queue.Empty:
                break


class SourceIOPool:
    def __init__(self, timeout=60):
        if not 0 < timeout <= 300:
            raise ValueError('Source timeout must be between zero and 300 seconds')
        self.timeout = timeout
        self.clients = {}
        self.lock = threading.Lock()
        self.closed = False

    def request(self, method, arguments, check_cancel=lambda: None):
        check_cancel()
        encoded = json.dumps({'method': method, 'arguments': arguments}, ensure_ascii=True).encode('utf8') + b'\n'
        if len(encoded) > MAX_MESSAGE_BYTES:
            raise ValueError('Source request exceeds size limit')
        with self.lock:
            if self.closed:
                raise RuntimeError('Source helpers are closed')
            name = threading.current_thread().name
            client = self.clients.get(name)
            if client is None or client.process.poll() is not None:
                if client is not None:
                    client.close()
                client = self.clients[name] = _Client()
        deadline = time.monotonic() + self.timeout
        while not client.lock.acquire(timeout=.05):
            check_cancel()
            if time.monotonic() >= deadline:
                raise TimeoutError('Timed out waiting for source helper')
        try:
            check_cancel()
            client.process.stdin.write(encoded)
            client.process.stdin.flush()
            while True:
                check_cancel()
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"源文件操作 {method} 超过 {self.timeout:g} 秒，未采用不完整结果: {arguments.get('path', '')}")
                try:
                    response = client.responses.get(timeout=.05)
                    break
                except queue.Empty:
                    continue
            if isinstance(response, Exception):
                raise response
            if 'error' in response:
                error = response['error']
                if error.get('errno') is not None:
                    raise OSError(error['errno'], error['message'], arguments.get('path'))
                if error['type'] == 'SoundFileDecodeError':
                    from .audio import SoundFileDecodeError
                    raise SoundFileDecodeError(error['message'])
                exception = {'ValueError': ValueError, 'MemoryError': MemoryError}.get(error['type'], RuntimeError)
                raise exception(error['message'])
            return response['result']
        except BaseException:
            client.close()
            raise
        finally:
            client.lock.release()

    def decode(self, path, check_cancel):
        import numpy as np
        samples, rate = self.request('decode', {'path': str(path)}, check_cancel)
        if type(rate) is not int or rate <= 0:
            raise ValueError('Invalid source sample rate')
        return np.frombuffer(samples, dtype=np.float32), rate

    def close(self):
        with self.lock:
            self.closed = True
            for client in self.clients.values():
                client.close()

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

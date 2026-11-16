from collections import deque
from concurrent.futures import CancelledError, ThreadPoolExecutor, TimeoutError
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import soundfile as sf


class AudioPrefetch:
    def __init__(self, paths, loader, check_cancel, *, depth=1, source_io=None):
        if isinstance(depth, bool) or not isinstance(depth, int) or not 1 <= depth <= 16:
            raise ValueError('Audio prefetch depth must be between 1 and 16')
        self.depth = depth
        self.pending = deque()
        self.paths = iter(map(Path, paths))
        self.loader = loader
        self.source_io = source_io
        self.check_cancel = check_cancel
        self.stopped = Event()
        self.executor = ThreadPoolExecutor(max_workers=depth, thread_name_prefix='sfx-audio-prefetch')
        self.path = None
        self.future = None
        self._advance()

    def _check(self):
        if self.stopped.is_set():
            raise CancelledError()
        self.check_cancel()

    def _decode(self, path):
        self._check()
        before = self._stat(path)
        if before.st_size > 64 * 1024 * 1024:
            return None
        try:
            if self.source_io is not None:
                info = SimpleNamespace(**self.source_io.request('audio_info', {'path': str(path)}, self._check))
            else:
                info = sf.info(path)
        except (RuntimeError, OSError):
            return None
        if info.duration > 120 or info.frames * info.channels * 4 > 64 * 1024 * 1024:
            return None
        waveform, rate = self.loader(path, check_cancel=self._check)
        self._check()
        after = self._stat(path)
        signature = before.st_size, before.st_mtime_ns
        if signature != (after.st_size, after.st_mtime_ns):
            raise ValueError('Audio source changed during prefetch')
        return waveform, rate, signature

    def _stat(self, path):
        if self.source_io is None:
            return path.stat()
        values = self.source_io.request('stat', {'path': str(path)}, self._check)
        return SimpleNamespace(st_size=values[0], st_mtime_ns=values[1])

    def _advance(self):
        if self.pending:
            self.pending.popleft()
        while len(self.pending) < self.depth and not self.stopped.is_set():
            path = next(self.paths, None)
            if path is None:
                break
            self.pending.append((path, self.executor.submit(self._decode, path)))
        self.path, self.future = self.pending[0] if self.pending else (None, None)

    def take(self, path):
        path = Path(path)
        if path != self.path or self.future is None:
            raise ValueError('Audio prefetch order mismatch')
        try:
            while True:
                self._check()
                try:
                    decoded = self.future.result(timeout=.05)
                    break
                except TimeoutError:
                    if self.future.done():
                        raise
            if decoded is not None:
                waveform, rate, signature = decoded
                stat = self._stat(path)
                if signature != (stat.st_size, stat.st_mtime_ns):
                    raise ValueError('Audio source changed after prefetch')
        finally:
            self._advance()
        if decoded is None:
            return self.loader(path, check_cancel=self._check)
        return waveform, rate

    def close(self):
        self.stopped.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.pending.clear()
        self.future = None

    def discard(self, path):
        if Path(path) == self.path:
            if self.future is not None:
                self.future.cancel()
            self._advance()

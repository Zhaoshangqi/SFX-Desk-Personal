from collections import deque
from concurrent.futures import CancelledError, ThreadPoolExecutor
import os
from threading import Event
from pathlib import Path
from types import SimpleNamespace


def metadata_workers(paths):
    network_workers = {'4': 4, '8': 8, '16': 16}.get(os.environ.get('SFX_SCAN_METADATA_WORKERS', '4'), 4)
    anchors = {Path(path).anchor for path in paths}
    if any(anchor.startswith(('\\\\', '//')) for anchor in anchors):
        return network_workers
    try:
        if any(str(Path(anchor).resolve()).startswith(('\\\\', '//')) for anchor in anchors if anchor):
            return network_workers
    except OSError:
        return 1
    return 1


class MetadataPrefetch:
    def __init__(self, paths, prepare, check_cancel=lambda: None, *, workers=4):
        if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 16:
            raise ValueError('Metadata workers must be between 1 and 16')
        self.paths = iter(paths)
        self.prepare = prepare
        self.check_cancel = check_cancel
        self.workers = workers
        self.pending = deque()
        self.stopped = Event()
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sfx-metadata') if workers > 1 else None

    def _check(self):
        if self.stopped.is_set():
            raise CancelledError()
        self.check_cancel()

    def _prepare(self, path):
        self._check()
        return self.prepare(path, self._check)

    def __iter__(self):
        if self.executor is None:
            for path in self.paths:
                if self.stopped.is_set():
                    break
                yield path, SimpleNamespace(result=lambda path=path: self._prepare(path))
            return
        while not self.stopped.is_set():
            while len(self.pending) < self.workers:
                try:
                    path = next(self.paths)
                except StopIteration:
                    break
                self.pending.append((path, self.executor.submit(self._prepare, path)))
            if not self.pending:
                break
            yield self.pending[0]
            self.pending.popleft()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stopped.set()
        if self.executor is not None:
            self.executor.shutdown(wait=True, cancel_futures=True)
        self.pending.clear()

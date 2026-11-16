from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError, CancelledError
import threading


class ClosingCache(dict):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def clear(self):
        self.owner.close()
        super().clear()


class AheadEmbeddingGroups:
    def __init__(self, group, rows, checkpoint, fatal_errors=(MemoryError,)):
        self.group = group
        self.rows = rows
        self.checkpoint = checkpoint
        self.fatal_errors = fatal_errors
        self.position = 0
        self.ready = deque()
        self.stopped = threading.Event()
        self.closed = False
        self.cache = ClosingCache(self)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='sfx-embedding-ahead')
        self.future = None
        self._submit()

    def _check(self):
        if self.stopped.is_set():
            raise CancelledError()
        self.checkpoint()

    def _produce(self, selected):
        output = []
        for row in selected:
            self._check()
            try:
                value = self.group.get(row)
            except self.fatal_errors:
                raise
            except Exception as error:
                value = error.with_traceback(None)
            output.append((row['path'], value))
        return output

    def _submit(self):
        if self.position >= len(self.rows):
            self.future = None
            return
        size = min(16, max(1, getattr(self.group.runtime, 'scan_group_workers', 4)))
        selected = self.rows[self.position:self.position + size]
        self.position += len(selected)
        self.future = self.executor.submit(self._produce, selected)

    def get(self, row):
        if self.closed:
            raise RuntimeError('Embedding pipeline is closed')
        while True:
            self._check()
            if not self.ready:
                if self.future is None:
                    raise ValueError('Embedding pipeline order mismatch')
                try:
                    result = self.future.result(timeout=.05)
                except TimeoutError:
                    if self.future.done():
                        raise
                    continue
                self.ready.extend(result)
                self._submit()
            path, value = self.ready.popleft()
            if path != row['path']:
                continue
            if isinstance(value, Exception):
                raise value
            return value

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.stopped.set()
        try:
            self.executor.shutdown(wait=True, cancel_futures=True)
        finally:
            self.ready.clear()
            self.group.cache.clear()
            self.future = None

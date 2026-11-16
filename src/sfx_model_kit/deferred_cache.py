from collections import deque
import logging
import threading


class DeferredCacheWrites:
    def __init__(self, max_items=32, max_bytes=4 * 1024 * 1024, priority=None):
        self._limit = max_items
        self._max_bytes = max_bytes
        self._bytes = 0
        self._queue = deque()
        self._condition = threading.Condition()
        self._closed = False
        self._discard = False
        self._thread = None
        self.priority = priority

    @property
    def pending(self):
        with self._condition:
            return len(self._queue)

    @property
    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def submit(self, callback, size):
        with self._condition:
            if self._closed or len(self._queue) >= self._limit or self._bytes + size > self._max_bytes:
                return False
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name='disposable-cache-writer', daemon=True)
                try:
                    self._thread.start()
                except RuntimeError:
                    self._thread = None
                    return False
            self._queue.append((callback, size))
            self._bytes += size
            self._condition.notify()
            return True

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._queue or self._closed)
                if not self._queue:
                    return
                callback, size = self._queue.popleft()
                self._bytes -= size
            try:
                if self.priority is not None:
                    self.priority.wait(self._checkpoint)
                self._checkpoint()
                callback()
            except Exception:
                logging.getLogger(__name__).debug('Disposable cache write skipped', exc_info=True)

    def _checkpoint(self):
        with self._condition:
            if self._discard:
                raise RuntimeError('Cache writer closed')

    def close(self, *, discard=False):
        with self._condition:
            self._closed = True
            self._discard = discard
            if discard:
                self._queue.clear()
                self._bytes = 0
            self._condition.notify_all()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join()

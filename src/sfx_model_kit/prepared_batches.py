from concurrent.futures import CancelledError
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread

from .audio_discovery import is_reserved_audio_directory, is_reserved_audio_filename


class PreparedBatches:
    def __init__(self, batches, prepare, check_cancel):
        self.batches = batches
        self.prepare = prepare
        self.check_cancel = check_cancel
        self.stopped = Event()
        self.queue = Queue(maxsize=1)
        self.thread = Thread(target=self._produce, name='sfx-scan-prepare', daemon=True)

    def _check(self):
        if self.stopped.is_set():
            raise CancelledError()
        self.check_cancel()

    def _publish(self, value, error=None, done=False):
        while not self.stopped.is_set():
            try:
                self.queue.put((value, error, done), timeout=.05)
                return True
            except Full:
                continue
        return False

    def _produce(self):
        try:
            source = self.batches(self._check) if callable(self.batches) else self.batches
            for batch in source:
                self._check()
                if not self._publish(self.prepare(batch, self._check)):
                    return
            self._publish(None, done=True)
        except BaseException as error:
            self._publish(None, error=error)

    def __iter__(self):
        while not self.stopped.is_set():
            try:
                value, error, done = self.queue.get(timeout=.05)
            except Empty:
                continue
            if error is not None:
                raise error
            if done:
                return
            yield value

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stopped.set()
        self.thread.join()


def directory_batches(root, extensions, errors, check_cancel, batch_size=32, *, walker=None):
    if batch_size < 1:
        raise ValueError('Batch size must be positive')
    if any(is_reserved_audio_directory(part) for part in Path(root).parts):
        return
    paths = []
    for parent, directories, names in (walker() if walker is not None else os.walk(root, followlinks=False, onerror=errors.append)):
        check_cancel()
        directories[:] = [
            name for name in directories
            if not is_reserved_audio_directory(name) and (walker is not None or not (Path(parent) / name).is_symlink())
        ]
        for name in names:
            check_cancel()
            if is_reserved_audio_filename(name):
                continue
            path = Path(parent) / name
            if path.suffix.lower() not in extensions:
                continue
            paths.append(path)
            if len(paths) >= batch_size:
                yield tuple(paths)
                paths.clear()
    if paths:
        yield tuple(paths)

import logging
import threading


class ColdPreparation:
    def __init__(self, load):
        self._load = load
        self._lock = threading.Lock()
        self._thread = None
        self._closed = False

    @property
    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        with self._lock:
            if self._closed or self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name='foreground-text-preparation', daemon=True)
            try:
                self._thread.start()
            except RuntimeError:
                self._thread = None

    def _run(self):
        try:
            self._load()
        except Exception:
            logging.getLogger(__name__).debug('Overlapped text preparation failed; foreground loading remains available', exc_info=True)

    def close(self):
        with self._lock:
            self._closed = True
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join()

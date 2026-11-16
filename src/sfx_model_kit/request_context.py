from contextlib import contextmanager
from contextvars import ContextVar
import threading


class RequestCancelled(RuntimeError):
    def __init__(self):
        super().__init__("请求已取消或被较新的请求替代")


class RequestContext:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.state = "queued"
        self.committed = False

    def checkpoint(self):
        with self.lock:
            if self.cancelled.is_set():
                raise RequestCancelled()

    def start(self):
        with self.lock:
            self.checkpoint()
            self.state = "running"

    def cancel(self):
        with self.lock:
            if self.committed:
                return "committed"
            if self.state == "finished":
                return "cancelled" if self.cancelled.is_set() else "not_found"
            self.cancelled.set()
            return "requested" if self.state == "running" else "cancelled"

    def commit(self):
        with self.lock:
            self.checkpoint()
            self.committed = True

    def commit_action(self, action):
        with self.lock:
            self.checkpoint()
            result = action()
            self.committed = True
            return result

    def finish(self):
        with self.lock:
            self.state = "finished"


_current = ContextVar("sfx_request_context", default=None)


@contextmanager
def request_context(context):
    previous = _current.set(context)
    try:
        yield context
    finally:
        _current.reset(previous)


def checkpoint():
    context = _current.get()
    if context is not None:
        context.checkpoint()


def commit():
    context = _current.get()
    if context is not None:
        context.commit()


def commit_action(action):
    context = _current.get()
    return action() if context is None else context.commit_action(action)

from contextvars import ContextVar
from contextlib import contextmanager, nullcontext
from functools import wraps
import json
from .local_data_path import local_data_path
import os
from pathlib import Path
import threading
import time
import uuid

from .request_context import RequestCancelled
from .search_watchdog import SearchDiagnostics


_active = ContextVar("sfx_search_trace", default=None)
_log_lock = threading.Lock()
MAX_LOG_BYTES = 1024 * 1024
_diagnostics = None
_diagnostics_lock = threading.Lock()
PHASES = frozenset(('validation', 'scope', 'keyword', 'translation', 'encoding', 'vectors',
                   'fusion', 'personalization', 'sorting', 'snapshot', 'history', 'page',
                   'history_restore', 'identity_validation', 'startup_cache', 'ann_preview',
                   'finalizing', 'done', 'other'))
DETAILS = frozenset(('lexical', 'identity', 'identity_wait', 'history', 'history_wait',
                    'snapshot_conversion', 'lock_wait', 'ann_preview', 'finalizing',
                    'history_lock_wait', 'history_condition_wait', 'history_sqlite_read',
                    'history_sqlite_write', 'history_primary_write', 'fts_lock_wait',
                    'fts_open', 'fts_verify', 'fts_sync', 'fts_query', 'fts_sqlite_write',
                    'page_identity', 'page_records', 'page_history', 'other'))


def diagnostics():
    global _diagnostics
    if _diagnostics is None and _diagnostics_lock.acquire(blocking=False):
        try:
            if _diagnostics is None:
                _diagnostics = SearchDiagnostics(lambda root, record: write_record(root, record))
        finally:
            _diagnostics_lock.release()
    return _diagnostics


class SearchTrace:
    def __init__(self):
        self.started = self.changed = time.perf_counter()
        self.phase = "validation"
        self.stages = {}
        self.details = {} if os.environ.get('SFX_SEARCH_DETAIL_TIMING') == '1' else None
        self.identifier = uuid.uuid4().hex
        self.thread_id = threading.get_ident()
        self.finished = False
        self.watch_state = ('validation', None)

    def stage(self, name, detail=None):
        if self.finished:
            return
        name = name if isinstance(name, str) and name in PHASES else 'other'
        detail = detail if isinstance(detail, str) and detail in DETAILS else None
        current = time.perf_counter()
        self.stages[self.phase] = self.stages.get(self.phase, 0) + (current - self.changed) * 1000
        self.changed = current
        self.phase = name
        self.watch_state = (name, detail)

    def finish(self, status):
        self.stage("done")
        self.finished = True
        return {"version": 1, "traceId": self.identifier, "status": status,
                "totalMs": round((self.changed - self.started) * 1000, 3),
                "stagesMs": {name: round(value, 3) for name, value in self.stages.items()},
                **({"detailsMs": {name: round(value, 3) for name, value in self.details.items()}} if self.details is not None else {}),
                "boundary": "backend-search-excludes-queue-and-ui"}


def stage(name, detail=None):
    trace = _active.get()
    if trace is not None:
        trace.stage(name, detail)


@contextmanager
def detail(name):
    """Label a bounded subphase without changing legacy exclusive stage totals."""
    trace = _active.get()
    previous = trace.watch_state if trace is not None else None
    state = None
    started = None
    if trace is not None and not trace.finished:
        label = name if isinstance(name, str) and name in DETAILS else 'other'
        state = (trace.phase, label)
        trace.watch_state = state
        if trace.details is not None:
            started = time.perf_counter()
    try:
        yield
    finally:
        if started is not None and not trace.finished:
            trace.details[label] = trace.details.get(label, 0) + (time.perf_counter() - started) * 1000
        if trace is not None and not trace.finished and trace.watch_state is state:
            trace.watch_state = previous


@contextmanager
def observed_lock(lock, name):
    """Label only acquisition; no checkpoint, scheduling callback or extra lock."""
    with detail(name):
        lock.acquire()
    try:
        yield
    finally:
        lock.release()


def write_record(root, record):
    payload = json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n"
    if len(payload.encode('utf8')) > 16384:
        return
    name = 'search-watchdog.jsonl' if record.get('kind') == 'slow-stage' else 'search-performance.jsonl'
    path = (Path(root) / 'logs' / name).resolve()
    if not local_data_path(path):
        return
    with _log_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size + len(payload.encode("utf8")) > MAX_LOG_BYTES:
            path.replace(path.with_suffix(".jsonl.1"))
        with path.open("a", encoding="utf8") as stream:
            stream.write(payload)


def trace_search(function):
    @wraps(function)
    def wrapped(self, *args, **kwargs):
        trace = SearchTrace()
        token = _active.set(trace)
        result = None
        status = "error"
        sink = None
        root = None
        try:
            root = getattr(self, 'data_root', None)
            if isinstance(root, (str, Path)):
                sink = diagnostics()
                if sink is not None:
                    sink.register(trace, root)
        except Exception:
            pass
        try:
            priority = getattr(self, "search_priority", None)
            with priority.foreground() if priority is not None else nullcontext():
                result = function(self, *args, **kwargs)
            status = "ok"
            return result
        except RequestCancelled:
            status = "cancelled"
            raise
        finally:
            record = trace.finish(status)
            _active.reset(token)
            if isinstance(result, dict):
                result["performance"] = record
            try:
                if sink is not None:
                    sink.unregister(trace)
                    sink.submit(root, record)
            except Exception:
                pass
    return wrapped

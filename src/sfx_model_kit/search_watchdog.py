"""Best-effort diagnostics: fixed daemon workers, bounded queue and active traces.

Only the searched thread's code locations are sampled; never locals, source
lines, exception messages or filenames. A blocked sink may lose diagnostics,
but cannot stall a search or create additional writer threads. Queued records
may drain after finish; no new samples are taken for a finished trace.
"""

import queue
import sys
import threading
import time


MAX_FRAMES = 32


def stack_locations(thread_id):
    frames = sys._current_frames()
    frame = frames.get(thread_id)
    del frames
    result = []
    try:
        while frame is not None and len(result) < MAX_FRAMES:
            module = frame.f_globals.get('__name__', '')
            trusted = (isinstance(module, str) and len(module) <= 128 and
                       (module.startswith('sfx_model_kit.') or module in
                        ('threading', 'queue', 'concurrent.futures._base')))
            function = frame.f_code.co_name
            result.append({'module': module if trusted else '<external>',
                           'function': function[:64] if trusted else '<external>',
                           'line': frame.f_lineno})
            frame = frame.f_back
    finally:
        del frame
    return result


class SearchDiagnostics:
    def __init__(self, writer, *, clock=time.monotonic, slow_seconds=2.0,
                 interval=5.0, max_samples=8, max_active=64, max_pending=128,
                 start=True):
        if (slow_seconds <= 0 or interval <= 0 or max_samples < 1 or
                max_active < 1 or max_pending < 1):
            raise ValueError('Diagnostic limits must be positive')
        self.writer, self.clock = writer, clock
        self.slow_seconds, self.interval = slow_seconds, interval
        self.max_samples, self.max_active = max_samples, max_active
        self.pending = queue.Queue(maxsize=max_pending)
        self.lock = threading.Lock()
        self.active = {}
        self.stopped = threading.Event()
        if start:
            try:
                threading.Thread(target=self._watch, name='search-watchdog', daemon=True).start()
                threading.Thread(target=self._write, name='search-diagnostic-writer', daemon=True).start()
            except Exception:
                self.stopped.set()
                raise

    @property
    def active_count(self):
        with self.lock:
            return len(self.active)

    @property
    def pending_count(self):
        return self.pending.qsize()

    def register(self, trace, root):
        if self.stopped.is_set() or not self.lock.acquire(blocking=False):
            return False
        try:
            if len(self.active) >= self.max_active:
                return False
            self.active[trace.identifier] = dict(trace=trace, root=root, state=trace.watch_state,
                                                 changed=self.clock(), last=None, samples=0)
            return True
        finally:
            self.lock.release()

    def unregister(self, trace):
        if self.lock.acquire(blocking=False):
            try:
                self.active.pop(trace.identifier, None)
            finally:
                self.lock.release()

    def submit(self, root, record):
        if self.stopped.is_set():
            return False
        try:
            self.pending.put_nowait((root, record))
            return True
        except queue.Full:
            return False

    def tick(self):
        if self.stopped.is_set() or not self.lock.acquire(blocking=False):
            return
        try:
            entries = list(self.active.values())
        finally:
            self.lock.release()
        for entry in entries:
            trace = entry['trace']
            if trace.finished:
                self.unregister(trace)
                continue
            now = self.clock()
            state = trace.watch_state
            if state is not entry['state']:
                entry['state'], entry['changed'] = state, now
            elapsed = now - entry['changed']
            if (elapsed < self.slow_seconds or entry['samples'] >= self.max_samples or
                    entry['last'] is not None and now - entry['last'] < self.interval):
                continue
            stack = stack_locations(trace.thread_id)
            if trace.finished or trace.watch_state is not state:
                continue
            entry['last'] = now
            entry['samples'] += 1
            self.submit(entry['root'], {'version': 1, 'kind': 'slow-stage',
                        'traceId': trace.identifier, 'phase': state[0], 'detail': state[1],
                        'phaseMs': round(elapsed * 1000, 3), 'sample': entry['samples'],
                        'stack': stack, 'boundary': 'python-stack-not-native-stack-or-cause'})

    def drain_one(self):
        try:
            root, record = self.pending.get_nowait()
        except queue.Empty:
            return False
        try:
            self.writer(root, record)
        except Exception:
            pass
        finally:
            self.pending.task_done()
        return True

    def _watch(self):
        while not self.stopped.wait(.1):
            try:
                self.tick()
            except Exception:
                pass

    def _write(self):
        while not self.stopped.is_set():
            if not self.drain_one():
                self.stopped.wait(.05)

    def close(self):
        self.stopped.set()
        if self.lock.acquire(blocking=False):
            try:
                self.active.clear()
            finally:
                self.lock.release()

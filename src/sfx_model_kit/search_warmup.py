"""One-shot, cooperative startup work with no service or model ownership."""

from collections.abc import Callable, Sequence
import math
import threading
import time

from .request_context import RequestCancelled, RequestContext, checkpoint, request_context
from .search_priority import SearchPriority


class SearchWarmup:
    """Run ordered callbacks in a private request context on one daemon thread.

    Callbacks use checkpoint(), never commit()/commit_action(), and own their
    resource synchronization. Results are ignored; no searches are synthesized.
    Cancellation is terminal for this helper, not for the containing service.
    """

    def __init__(
        self,
        stages: Sequence[tuple[str, Callable[[], object]]],
        delay_seconds: float = 1,
        *,
        priority: SearchPriority | None = None,
    ):
        self._validate_timeout(delay_seconds, "delay_seconds")
        self._stages = tuple(stages)
        self._total = len(self._stages)
        self._delay_seconds = delay_seconds
        self._priority = priority
        self._lock = threading.Lock()
        self._context = RequestContext()
        self._thread = None
        self._state = "idle"
        self._stage = None
        self._completed = []
        self._errors = []

    @staticmethod
    def _validate_timeout(seconds, name):
        if not math.isfinite(seconds) or not 0 <= seconds <= threading.TIMEOUT_MAX:
            raise ValueError(f"{name} must be finite and between 0 and {threading.TIMEOUT_MAX}")

    @staticmethod
    def _error(stage, error):
        name = type(error).__name__
        try:
            message = f"{name}: {error}"
        except BaseException:
            message = name
        return {"stage": stage, "error": message[:512]}

    def start(self) -> None:
        """Schedule once without waiting for callbacks; terminal states are no-ops."""
        with self._lock:
            if self._state != "idle":
                return
            self._state = "waiting"
            try:
                self._thread = threading.Thread(target=self._run, name="search-warmup", daemon=True)
                self._thread.start()
            except BaseException as error:
                self._thread = None
                self._errors.append(self._error(None, error))
                self._state = "partial"
                self._stages = ()
                self._context.finish()

    def cancel(self) -> None:
        """Cancel only this warmup; ready/partial outcomes remain unchanged."""
        with self._lock:
            if self._state in {"ready", "partial", "cancelled", "closed"}:
                return
            self._state = "cancelled"
            self._context.cancel()
            if self._thread is None:
                self._stages = ()
                self._context.finish()

    def status(self) -> dict:
        """Copy state/stage/total/completed/errors/alive without exposing objects.

        States: idle, waiting, running, ready (all succeeded), partial (errors),
        cancelled, closed. Completed names mean callbacks returned normally.
        Cancelled/closed can still have an admitted callback and alive=True.
        Errors contain stage names (None for worker errors) and bounded text.
        """
        with self._lock:
            return {
                "state": self._state,
                "stage": self._stage,
                "total": self._total,
                "completed": list(self._completed),
                "errors": [dict(error) for error in self._errors],
                "alive": self._thread is not None and self._thread.is_alive(),
            }

    def close(self, timeout_seconds: float = 1.0) -> bool:
        """Cancel and join for at most timeout_seconds; never reopen.

        True means no worker remains. False means an admitted callback is still
        alive: the owner must defer shared-resource teardown and can close again.
        Native calls cannot be forcibly stopped. Self-close never self-joins.
        """
        self._validate_timeout(timeout_seconds, "timeout_seconds")
        with self._lock:
            self._state = "closed"
            self._context.cancel()
            worker = self._thread
            if worker is None:
                self._stages = ()
                self._context.finish()
        if worker is None:
            return True
        if worker is threading.current_thread():
            return False
        try:
            worker.join(timeout_seconds)
        except RuntimeError:
            pass
        return not worker.is_alive()

    def background_checkpoint(self) -> None:
        """Yield between bounded steps, outside shared locks; never preempt native calls.

        Stage callbacks may call this between their own chunks. Cancellation
        belongs to this warmup even when no ambient request context is set.
        """
        self._context.checkpoint()
        if self._priority is not None:
            self._priority.wait(self._context.checkpoint)
        self._context.checkpoint()

    def _run(self):
        try:
            if self._context.cancelled.wait(self._delay_seconds):
                return
            with request_context(self._context):
                self._context.start()
                for name, callback in self._stages:
                    self.background_checkpoint()
                    with self._lock:
                        checkpoint()
                        self._state = "running"
                        self._stage = name
                    try:
                        checkpoint()
                        callback()
                    except RequestCancelled:
                        raise
                    except BaseException as error:
                        failure = self._error(name, error)
                        with self._lock:
                            self._errors.append(failure)
                    else:
                        with self._lock:
                            self._completed.append(name)
                    finally:
                        with self._lock:
                            self._stage = None
                    checkpoint()
                with self._lock:
                    if self._state not in {"cancelled", "closed"}:
                        self._state = "partial" if self._errors else "ready"
        except RequestCancelled:
            self.cancel()
        except BaseException as error:
            failure = self._error(None, error)
            with self._lock:
                self._errors.append(failure)
                if self._state not in {"cancelled", "closed"}:
                    self._state = "partial"
        finally:
            self._context.finish()
            with self._lock:
                self._stage = None
                self._stages = ()


class SearchWarmupLanes:
    """Independent ordered lanes with the SearchWarmup lifecycle interface.

    Pass a mapping of lane names to stage sequences before start; additional
    background work can be supplied as another lane without model dependencies.
    Each lane has its own request context. Status retains aggregate fields and
    adds copied per-lane snapshots; completed is not a global execution order.
    Call background_checkpoint only outside shared resource locks.
    """

    def __init__(self, lanes, delay_seconds=1, *, priority=None):
        SearchWarmup._validate_timeout(delay_seconds, "delay_seconds")
        self._lanes = {name: SearchWarmup(stages, delay_seconds, priority=priority)
                       for name, stages in lanes.items()}
        self._priority = priority
        self._context = RequestContext()
        self._lock = threading.Lock()
        self._state = "idle"

    def start(self):
        with self._lock:
            if self._state != "idle":
                return
            self._state = "waiting"
            for lane in self._lanes.values():
                lane.start()

    def _status(self):
        lanes = {name: lane.status() for name, lane in self._lanes.items()}
        states = {snapshot['state'] for snapshot in lanes.values()}
        state = self._state
        if state not in {"idle", "closed", "cancelled"}:
            if 'running' in states:
                state = 'running'
            elif states & {'idle', 'waiting'}:
                state = 'waiting'
            elif 'cancelled' in states:
                state = 'cancelled'
            else:
                state = 'partial' if 'partial' in states else 'ready'
        return dict(
            state=state,
            stage=next((snapshot['stage'] for snapshot in lanes.values() if snapshot['stage'] is not None), None),
            total=sum(snapshot['total'] for snapshot in lanes.values()),
            completed=[stage for snapshot in lanes.values() for stage in snapshot['completed']],
            errors=[dict(error, lane=name) for name, snapshot in lanes.items() for error in snapshot['errors']],
            alive=any(snapshot['alive'] for snapshot in lanes.values()), lanes=lanes,
        )

    def status(self):
        with self._lock:
            return self._status()

    def cancel(self):
        with self._lock:
            if self._state in {'cancelled', 'closed'} or self._status()['state'] in {'ready', 'partial'}:
                return
            self._state = 'cancelled'
            self._context.cancel()
            for lane in self._lanes.values():
                lane.cancel()

    def close(self, timeout_seconds=1.0):
        """Cancel every lane first, then join within one shared time budget."""
        SearchWarmup._validate_timeout(timeout_seconds, "timeout_seconds")
        deadline = time.monotonic() + timeout_seconds
        with self._lock:
            self._state = 'closed'
            self._context.cancel()
            for lane in self._lanes.values():
                lane.cancel()
        results = [lane.close(max(0, deadline - time.monotonic())) for lane in self._lanes.values()]
        return all(results)

    def background_checkpoint(self):
        def check():
            checkpoint()
            self._context.checkpoint()

        check()
        if self._priority is not None:
            self._priority.wait(check)
        check()

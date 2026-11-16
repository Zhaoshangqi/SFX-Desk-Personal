from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import threading
import time

import pytest

from sfx_model_kit.request_context import (
    RequestCancelled,
    RequestContext,
    checkpoint,
    request_context,
)


@pytest.fixture
def make_warmup():
    instances = []

    def create(stages, **kwargs):
        module = importlib.import_module("sfx_model_kit.search_warmup")
        instance = module.SearchWarmup(stages, **kwargs)
        instances.append(instance)
        return instance

    yield create
    for instance in instances:
        assert instance.close(timeout_seconds=3)


def finished_status(instance):
    deadline = time.monotonic() + 3
    pause = threading.Event()
    while time.monotonic() < deadline:
        snapshot = instance.status()
        if not snapshot["alive"]:
            return snapshot
        pause.wait(0.001)
    pytest.fail(f"Warmup did not stop: {instance.status()}")


def test_idle_status_is_a_small_serializable_snapshot(make_warmup):
    calls = []
    instance = make_warmup([("translation", lambda: calls.append("translation"))])
    assert instance.status() == {
        "state": "idle", "stage": None, "total": 1,
        "completed": [], "errors": [], "alive": False,
    }
    assert json.loads(json.dumps(instance.status())) == instance.status()
    assert calls == []


def test_start_is_nonblocking_daemon_and_idempotent(make_warmup):
    entered = threading.Event()
    release = threading.Event()
    calls = []
    workers = []

    def gated_stage():
        workers.append(threading.current_thread())
        calls.append("translation")
        entered.set()
        assert release.wait(3)

    instance = make_warmup([("translation", gated_stage)], delay_seconds=0)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            started = executor.submit(instance.start)
            assert started.result(timeout=1) is None
            assert entered.wait(1)
            for attempt in range(10):
                assert instance.start() is None
            assert instance.status()["state"] == "running"
            assert instance.status()["stage"] == "translation"
            assert instance.status()["alive"] is True
            assert workers[0].daemon
            assert workers[0] is not threading.current_thread()
            assert calls == ["translation"]
    finally:
        release.set()
    assert finished_status(instance)["state"] == "ready"
    instance.start()
    assert calls == ["translation"]


def test_default_delay_waits_and_cancel_interrupts_it(make_warmup):
    called = threading.Event()
    instance = make_warmup([("text", called.set)])
    instance.start()
    assert instance.status()["state"] == "waiting"
    assert not called.is_set()
    instance.cancel()
    assert finished_status(instance)["state"] == "cancelled"
    assert not called.is_set()


def test_long_delay_is_cancelled_without_waiting_for_timeout(make_warmup):
    called = threading.Event()
    instance = make_warmup([("text", called.set)], delay_seconds=60)
    instance.start()
    instance.cancel()
    assert finished_status(instance)["state"] == "cancelled"
    assert not called.is_set()


def test_stages_run_in_order_and_input_sequence_is_copied(make_warmup):
    calls = []
    stages = [(name, lambda name=name: calls.append(name)) for name in ("translation", "text", "cache")]
    instance = make_warmup(stages, delay_seconds=0)
    stages.clear()
    instance.start()
    assert finished_status(instance) == {
        "state": "ready", "stage": None, "total": 3,
        "completed": ["translation", "text", "cache"], "errors": [], "alive": False,
    }
    assert calls == ["translation", "text", "cache"]


def test_empty_stage_sequence_becomes_ready(make_warmup):
    instance = make_warmup([], delay_seconds=0)
    instance.start()
    assert finished_status(instance)["state"] == "ready"


@pytest.mark.parametrize("failure", [FileNotFoundError("missing translation"), SystemExit("stage exit")])
def test_stage_failure_is_isolated_and_no_exception_leaks(make_warmup, monkeypatch, failure):
    leaked = []
    monkeypatch.setattr(threading, "excepthook", leaked.append)
    calls = []

    def fail_translation():
        calls.append("translation")
        raise failure

    instance = make_warmup([
        ("translation", fail_translation), ("text", lambda: calls.append("text")),
    ], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "partial"
    assert snapshot["completed"] == ["text"]
    assert snapshot["errors"] == [{"stage": "translation", "error": f"{type(failure).__name__}: {failure}"}]
    assert snapshot["stage"] is None
    assert calls == ["translation", "text"]
    assert leaked == []
    instance.start()
    instance.cancel()
    assert instance.status() == snapshot


def test_all_failures_still_finish_partial(make_warmup):
    def fail():
        raise RuntimeError("unavailable")

    instance = make_warmup([("translation", fail), ("text", fail)], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "partial"
    assert snapshot["completed"] == []
    assert [error["stage"] for error in snapshot["errors"]] == ["translation", "text"]


def test_cancel_before_start_prevents_all_stages_and_restart(make_warmup):
    called = threading.Event()
    instance = make_warmup([("text", called.set)], delay_seconds=0)
    assert instance.cancel() is None
    instance.cancel()
    instance.start()
    assert instance.status()["state"] == "cancelled"
    assert instance.status()["alive"] is False
    assert not called.is_set()


def test_cancel_between_stages_keeps_finished_stage_and_skips_rest(make_warmup):
    calls = []

    def first():
        calls.append("translation")
        instance.cancel()

    instance = make_warmup([("translation", first), ("text", lambda: calls.append("text"))], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "cancelled"
    assert snapshot["completed"] == ["translation"]
    assert snapshot["errors"] == []
    assert calls == ["translation"]


def test_cancel_inside_callback_uses_existing_checkpoint_and_is_scope_local(make_warmup):
    entered = threading.Event()
    release = threading.Event()
    cancelled = threading.Event()
    calls = []

    def stage():
        checkpoint()
        entered.set()
        assert release.wait(3)
        try:
            checkpoint()
        except RequestCancelled:
            cancelled.set()
            raise
        calls.append("published")

    instance = make_warmup([("translation", stage), ("text", lambda: calls.append("text"))], delay_seconds=0)
    foreground = RequestContext()
    foreground.start()
    try:
        with request_context(foreground):
            instance.start()
            assert entered.wait(1)
            instance.cancel()
            checkpoint()
            assert not foreground.cancelled.is_set()
        release.set()
        assert finished_status(instance)["state"] == "cancelled"
        assert cancelled.is_set()
        assert instance.status()["errors"] == []
        assert instance.status()["completed"] == []
        assert calls == []
        checkpoint()
    finally:
        release.set()
        foreground.finish()


def test_cancelled_calling_context_is_not_inherited(make_warmup):
    called = threading.Event()
    caller = RequestContext()
    caller.cancel()

    def stage():
        checkpoint()
        called.set()

    with request_context(caller):
        instance = make_warmup([("text", stage)], delay_seconds=0)
        instance.start()
        assert finished_status(instance)["state"] == "ready"
        with pytest.raises(RequestCancelled):
            checkpoint()
    assert called.is_set()


def test_callback_request_cancelled_stops_sequence_without_error(make_warmup):
    called = threading.Event()

    def cancelled_stage():
        raise RequestCancelled()

    instance = make_warmup([("translation", cancelled_stage), ("text", called.set)], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "cancelled"
    assert snapshot["errors"] == []
    assert not called.is_set()


def test_cancel_after_ready_preserves_success(make_warmup):
    instance = make_warmup([("text", checkpoint)], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    instance.cancel()
    assert instance.status() == snapshot
    assert snapshot["state"] == "ready"


@pytest.mark.parametrize("started", [False, True])
def test_close_before_work_is_terminal_and_joined(make_warmup, started):
    called = threading.Event()
    instance = make_warmup([("text", called.set)], delay_seconds=60)
    if started:
        instance.start()
    assert instance.close() is True
    instance.start()
    instance.cancel()
    assert instance.close() is True
    assert instance.status()["state"] == "closed"
    assert instance.status()["alive"] is False
    assert not called.is_set()


def test_close_of_noncancellable_stage_is_bounded_and_never_runs_next(make_warmup):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def native_stage():
        entered.set()
        assert release.wait(3)
        calls.append("native-returned")

    instance = make_warmup([("translation", native_stage), ("text", lambda: calls.append("text"))], delay_seconds=0)
    try:
        instance.start()
        assert entered.wait(1)
        before = time.monotonic()
        assert instance.close(timeout_seconds=0.02) is False
        assert time.monotonic() - before < 0.5
        assert instance.status()["state"] == "closed"
        assert instance.status()["alive"] is True
        assert instance.status()["stage"] == "translation"
        instance.start()
        assert instance.close(timeout_seconds=0) is False
    finally:
        release.set()
    snapshot = finished_status(instance)
    assert instance.close() is True
    assert snapshot["state"] == "closed"
    assert snapshot["stage"] is None
    assert calls == ["native-returned"]


def test_close_from_callback_does_not_self_join_or_leak(make_warmup):
    results = []
    called = threading.Event()

    def first():
        results.append(instance.close())

    instance = make_warmup([("translation", first), ("text", called.set)], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert results == [False]
    assert snapshot["state"] == "closed"
    assert snapshot["errors"] == []
    assert not called.is_set()


def test_status_snapshots_are_deep_copies(make_warmup):
    def fail():
        raise RuntimeError("missing")

    instance = make_warmup([("translation", fail), ("text", checkpoint)], delay_seconds=0)
    instance.start()
    expected = finished_status(instance)
    snapshot = instance.status()
    snapshot["state"] = "tampered"
    snapshot["completed"].append("tampered")
    snapshot["errors"][0]["error"] = "tampered"
    snapshot["errors"].append({"stage": None, "error": "tampered"})
    assert instance.status() == expected
    assert json.loads(json.dumps(expected)) == expected


def test_concurrent_start_cancel_close_and_status_are_thread_safe(make_warmup):
    for attempt in range(20):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def stage():
            calls.append("text")
            entered.set()
            assert release.wait(3)

        instance = make_warmup([("text", stage)], delay_seconds=0)
        try:
            with ThreadPoolExecutor(max_workers=8) as executor:
                starters = [executor.submit(instance.start) for reader in range(16)]
                for starter in starters:
                    assert starter.result(timeout=1) is None
                assert entered.wait(1)

                def read_status():
                    for sample in range(30):
                        snapshot = instance.status()
                        assert snapshot["state"] in {"running", "cancelled", "closed"}
                        assert snapshot["stage"] == "text"
                        assert snapshot["alive"] is True
                        json.dumps(snapshot)
                        snapshot["completed"].append("tampered")
                        snapshot["errors"].append({"stage": None, "error": "tampered"})

                futures = [executor.submit(read_status) for reader in range(6)]
                futures.append(executor.submit(instance.cancel))
                futures.append(executor.submit(instance.close, timeout_seconds=0))
                for future in futures:
                    future.result(timeout=2)
        finally:
            release.set()
        snapshot = finished_status(instance)
        assert snapshot["state"] == "closed"
        assert snapshot["completed"] == ["text"]
        assert snapshot["errors"] == []
        assert calls == ["text"]


@pytest.mark.parametrize("seconds", [-1, float("inf"), float("nan")])
def test_invalid_delay_is_rejected(make_warmup, seconds):
    with pytest.raises(ValueError, match="delay_seconds"):
        make_warmup([], delay_seconds=seconds)


@pytest.mark.parametrize("seconds", [-1, float("inf"), float("nan")])
def test_invalid_close_timeout_is_rejected_without_changing_state(make_warmup, seconds):
    instance = make_warmup([])
    with pytest.raises(ValueError, match="timeout_seconds"):
        instance.close(timeout_seconds=seconds)
    assert instance.status()["state"] == "idle"


def test_delay_expires_before_stage_is_called(make_warmup):
    started_at = time.monotonic()
    observed_at = []
    instance = make_warmup([("text", lambda: observed_at.append(time.monotonic()))], delay_seconds=0.03)
    instance.start()
    assert finished_status(instance)["state"] == "ready"
    assert observed_at[0] - started_at >= 0.03


def test_close_joins_cooperative_callback_before_returning(make_warmup):
    entered = threading.Event()
    exited = threading.Event()
    pause = threading.Event()
    called = threading.Event()

    def cooperative_stage():
        try:
            entered.set()
            while not pause.wait(0.005):
                checkpoint()
        finally:
            exited.set()

    instance = make_warmup([("translation", cooperative_stage), ("text", called.set)], delay_seconds=0)
    try:
        instance.start()
        assert entered.wait(1)
        assert instance.close() is True
        assert exited.is_set()
        assert instance.status()["state"] == "closed"
        assert instance.status()["alive"] is False
        assert instance.status()["errors"] == []
        assert not called.is_set()
    finally:
        pause.set()


def test_cancellation_preserves_prior_errors_instead_of_becoming_partial(make_warmup):
    def failed_translation():
        raise FileNotFoundError("missing")

    instance = make_warmup([
        ("translation", failed_translation),
        ("text", lambda: instance.cancel()),
        ("cache", lambda: pytest.fail("Cancelled cache stage ran")),
    ], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "cancelled"
    assert snapshot["completed"] == ["text"]
    assert snapshot["errors"] == [{"stage": "translation", "error": "FileNotFoundError: missing"}]


def test_error_messages_are_bounded_and_bad_stringification_is_isolated(make_warmup):
    class UnprintableError(Exception):
        def __str__(self):
            raise RuntimeError("broken formatter")

    def long_error():
        raise RuntimeError("missing " * 1000)

    def unprintable_error():
        raise UnprintableError()

    instance = make_warmup([
        ("translation", long_error), ("cache", unprintable_error), ("text", checkpoint),
    ], delay_seconds=0)
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot["state"] == "partial"
    assert snapshot["completed"] == ["text"]
    assert len(snapshot["errors"][0]["error"]) == 512
    assert snapshot["errors"][1] == {"stage": "cache", "error": "UnprintableError"}
    json.dumps(snapshot)


def test_thread_start_failure_is_reported_without_leaking_or_retrying(make_warmup, monkeypatch):
    called = threading.Event()
    starts = []

    def failed_start(worker):
        starts.append(worker)
        raise RuntimeError("thread unavailable")

    monkeypatch.setattr(threading.Thread, "start", failed_start)
    instance = make_warmup([("text", called.set)], delay_seconds=0)
    instance.start()
    assert instance.status()["state"] == "partial"
    assert instance.status()["alive"] is False
    assert instance.status()["errors"] == [{"stage": None, "error": "RuntimeError: thread unavailable"}]
    instance.start()
    instance.cancel()
    assert instance.status()["state"] == "partial"
    assert len(starts) == 1
    assert instance.close() is True
    assert not called.is_set()


def test_start_racing_close_always_stays_closed_and_never_restarts(make_warmup):
    for attempt in range(40):
        barrier = threading.Barrier(2)
        calls = []
        instance = make_warmup([("text", lambda: calls.append("text"))], delay_seconds=0)

        def start():
            barrier.wait(timeout=2)
            instance.start()

        def close():
            barrier.wait(timeout=2)
            return instance.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            starting = executor.submit(start)
            closing = executor.submit(close)
            assert starting.result(timeout=3) is None
            assert closing.result(timeout=3) is True
        snapshot = instance.status()
        assert snapshot["state"] == "closed"
        assert snapshot["alive"] is False
        assert snapshot["stage"] is None
        assert snapshot["errors"] == []
        assert len(calls) <= 1
        instance.start()
        assert instance.status() == snapshot


def test_native_timeout_overflow_is_rejected_before_scheduling(make_warmup):
    seconds = threading.TIMEOUT_MAX * 2
    with pytest.raises(ValueError, match="delay_seconds"):
        make_warmup([], delay_seconds=seconds)
    instance = make_warmup([])
    with pytest.raises(ValueError, match="timeout_seconds"):
        instance.close(timeout_seconds=seconds)
    assert instance.status()["state"] == "idle"


@pytest.mark.parametrize("cancel", [False, True])
def test_priority_blocks_next_stage_and_wait_is_cancellable(make_warmup, cancel):
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    first = threading.Event()
    release = threading.Event()
    second = threading.Event()

    def native_stage():
        first.set()
        assert release.wait(3)

    instance = make_warmup(
        [("native", native_stage), ("next", second.set)],
        delay_seconds=0, priority=priority,
    )
    try:
        instance.start()
        assert first.wait(1)
        with priority.foreground():
            release.set()
            assert not second.wait(.15)
            if cancel:
                instance.cancel()
                assert finished_status(instance)["state"] == "cancelled"
    finally:
        release.set()
    snapshot = finished_status(instance)
    assert snapshot["state"] == ("cancelled" if cancel else "ready")
    assert second.is_set() is not cancel


def test_priority_wait_before_first_stage_closes_without_foreground_finishing(make_warmup):
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    called = threading.Event()
    instance = make_warmup([("text", called.set)], delay_seconds=0, priority=priority)
    with priority.foreground():
        instance.start()
        assert not called.wait(.1)
        assert instance.close(timeout_seconds=1)
    assert not called.is_set()


def test_explicit_warmup_checkpoint_yields_inside_stage(make_warmup):
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    entered = threading.Event()
    release = threading.Event()
    next_step = threading.Event()

    def stage():
        entered.set()
        assert release.wait(3)
        instance.background_checkpoint()
        next_step.set()

    instance = make_warmup([("bounded", stage)], delay_seconds=0, priority=priority)
    try:
        instance.start()
        assert entered.wait(1)
        with priority.foreground():
            release.set()
            assert not next_step.wait(.1)
            assert instance.close(timeout_seconds=1)
    finally:
        release.set()
    assert not next_step.is_set()

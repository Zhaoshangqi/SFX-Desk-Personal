import io
import json
import os
import queue
import subprocess
import sys
import threading
import time

import pytest

from sfx_model_kit import desktop_worker
from sfx_model_kit.request_context import (
    RequestCancelled,
    RequestContext,
    checkpoint,
    commit,
    request_context,
)
from sfx_model_kit.request_scheduler import (
    DuplicateRequestId,
    RequestScheduler,
    SCOPES,
    WorkerBusy,
)
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_worker_scheduling import OutputPipe


def token(scope="search", generation=1):
    return {"scope": scope, "generation": generation}


def wait_until(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    sleeper = threading.Event()
    while not predicate():
        assert time.monotonic() < deadline, "review condition did not become true"
        sleeper.wait(0.005)


class GatedOutput(OutputPipe):
    def __init__(self):
        super().__init__()
        self.flushing = threading.Event()
        self.release = threading.Event()

    def flush(self):
        self.flushing.set()
        assert self.release.wait(10), "review output gate was not released"


class ObservedInput:
    def __init__(self):
        self.frames = queue.Queue()
        self.cancel_read = threading.Event()

    def readline(self, size):
        frame = self.frames.get(timeout=10)
        assert len(frame) <= size
        if frame.endswith(b"\n") and json.loads(frame).get("id") == "cancel-victim":
            self.cancel_read.set()
        return frame

    def send(self, request_id, method, params=None, **envelope):
        request = {"version": 1, "id": request_id, "method": method,
                   "params": {} if params is None else params, **envelope}
        self.frames.put((json.dumps(request) + "\n").encode())


class ObservedServer:
    def __init__(self, monkeypatch, dispatch, output):
        self.input = ObservedInput()
        self.output = output
        self.errors = []
        self.scheduler = None
        self.emitting = queue.Queue()
        ready = threading.Event()
        server = self

        class Scheduler(RequestScheduler):
            def _emit(self, response, completed_id=None):
                server.emitting.put(response.get("id"))
                return super()._emit(response, completed_id)

        def create_scheduler(*args, **kwargs):
            self.scheduler = Scheduler(*args, **kwargs)
            ready.set()
            return self.scheduler

        monkeypatch.setattr(desktop_worker, "RequestScheduler", create_scheduler)
        service = type("ReviewService", (), {"dispatch": staticmethod(dispatch)})()

        def run():
            try:
                desktop_worker.serve(self.input, self.output, service)
            except BaseException as error:
                self.errors.append(error)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        assert ready.wait(2)

    def finish(self, expected_error=None):
        self.input.frames.put(b"")
        self.thread.join(timeout=3)
        assert not self.thread.is_alive(), "review server did not drain EOF"
        if expected_error is None:
            assert not self.errors
        else:
            assert len(self.errors) == 1 and isinstance(self.errors[0], expected_error)
        assert not self.scheduler.pending
        assert not self.scheduler.contexts
        assert not self.scheduler.control_pending
        assert not self.scheduler.rejected_pending
        assert self.scheduler.pending_bytes == 0
        assert self.scheduler.responses.empty()
        assert self.scheduler.urgent_responses.empty()
        assert self.scheduler.writer_closing.is_set()
        assert not self.scheduler.writer.is_alive()
        assert not any(executor.is_alive() for executor in self.scheduler.executors)


@pytest.mark.parametrize("obstruction", ["supersede", "rejection", "capabilities"])
def test_reserved_cancel_intake_survives_full_business_response_queue(monkeypatch, obstruction):
    victim_entered = threading.Event()
    victim_release = threading.Event()
    victim_finished = threading.Event()
    query_entered = threading.Event()
    query_release = threading.Event()
    published = []
    output = GatedOutput()

    def dispatch(method, params):
        if method == "preview":
            victim_entered.set()
            assert victim_release.wait(10)
            try:
                checkpoint()
                commit()
                published.append("victim")
            finally:
                victim_finished.set()
        if params.get("hold_query"):
            query_entered.set()
            assert query_release.wait(10)
        return {}

    server = ObservedServer(monkeypatch, dispatch, output)
    cancellation_processed = False
    reserved_before_cancel = None
    try:
        server.input.send("victim", "preview", scheduling=token("preview"))
        assert victim_entered.wait(2)
        context = server.scheduler.contexts["victim"][1]
        if obstruction == "supersede":
            server.input.send("query-owner", "search", {"hold_query": True})
            assert query_entered.wait(2)
            server.input.send("queued-old", "search", scheduling=token())
            wait_until(lambda: "queued-old" in server.scheduler.contexts)
        server.input.send("flush-owner", "health")
        assert output.flushing.wait(2)
        for index in range(8):
            server.input.send(f"response-{index}", "health")
        wait_until(lambda: server.scheduler.responses.qsize() == 8)
        if obstruction == "supersede":
            server.input.send("queued-new", "search", scheduling=token(generation=2))
            blocked_response = "queued-old"
        elif obstruction == "rejection":
            server.input.send("bad-token", "search", scheduling=token(generation=True))
            blocked_response = "bad-token"
        else:
            server.input.send("capabilities", "worker_capabilities")
            blocked_response = "capabilities"
        while server.emitting.get(timeout=2) != blocked_response:
            pass
        reserved_before_cancel = len(server.scheduler.control_pending)
        server.input.send("cancel-victim", "cancel_request", token("preview"))
        assert server.input.cancel_read.wait(2)
        cancellation_processed = context.cancelled.wait(0.5)
        victim_release.set()
        assert victim_finished.wait(2)
    finally:
        victim_release.set()
        query_release.set()
        output.release.set()
        server.finish()
    responses = list(output.frames.queue)
    receipt = next(response for response in responses if response["id"] == "cancel-victim")
    assert cancellation_processed, (
        f"cancel was read with only {reserved_before_cancel}/8 control slots occupied, "
        f"but {obstruction} blocked intake on business responses; "
        f"published={published}, late receipt={receipt['result']['status']}"
    )
    assert not published


def test_invalid_scheduling_response_owns_id_until_flush(monkeypatch):
    dispatched = threading.Event()
    output = GatedOutput()

    def dispatch(method, params):
        dispatched.set()
        return {"ran": True}

    server = ObservedServer(monkeypatch, dispatch, output)
    try:
        server.input.send("same-id", "search", scheduling=token(generation=True))
        assert output.flushing.wait(2)
        server.input.send("same-id", "search", scheduling=token())
        duplicate_dispatched = dispatched.wait(0.5)
    finally:
        output.release.set()
        server.finish()
    responses = list(output.frames.queue)
    assert not duplicate_dispatched, f"unflushed rejected ID dispatched again: {responses}"
    assert responses[1]["id"] is None
    assert responses[1]["error"]["code"] == "DuplicateRequestId"


def test_pruned_id_and_bytes_remain_owned_until_cancelled_response_flush():
    entered = threading.Event()
    release = threading.Event()
    output = GatedOutput()
    calls = []

    def dispatch(method, params):
        calls.append(method)
        entered.set()
        assert release.wait(10)
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response,
                                 max_in_flight=2, max_request_bytes=20)
    try:
        scheduler.submit("owner", "search", {}, 10)
        assert entered.wait(2)
        scheduler.submit("pruned", "search", {}, 10, scheduling=token())
        scheduler.submit("cancel", "cancel_request", token(), 10)
        assert output.flushing.wait(2)
        with scheduler.condition:
            assert scheduler.pending["pruned"] == 10
            assert scheduler.pending_bytes == 20
            assert not scheduler.queues["query"]
            assert scheduler.contexts["pruned"][1].state == "finished"
        with pytest.raises(DuplicateRequestId):
            scheduler.submit("pruned", "health", {}, 1)
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "health", {}, 1)
        scheduler.submit("cancel-again", "cancel_request", token(), 10)
        assert calls == ["search"]
    finally:
        release.set()
        output.release.set()
        scheduler.finish()
    responses = list(output.frames.queue)
    assert len([response for response in responses if response["id"] == "pruned"]) == 1
    assert not scheduler.pending and not scheduler.contexts and not scheduler.control_pending
    assert scheduler.pending_bytes == 0


@pytest.mark.parametrize("budget", ["slots", "bytes", "lane"])
def test_rejected_generation_preserves_queued_scope_and_can_be_retried(budget):
    entered = threading.Event()
    release = threading.Event()
    output = OutputPipe()
    calls = []
    limits = {"slots": {"max_in_flight": 2}, "bytes": {"max_request_bytes": 20},
              "lane": {"max_lane_pending": 1}}[budget]

    def dispatch(method, params):
        calls.append(params["name"])
        if params["name"] == "owner":
            entered.set()
            assert release.wait(10)
        checkpoint()
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response, **limits)
    try:
        scheduler.submit("owner", "search", {"name": "owner"}, 10)
        assert entered.wait(2)
        scheduler.submit("accepted", "search", {"name": "accepted"}, 10, scheduling=token())
        context = scheduler.contexts["accepted"][1]
        with pytest.raises(WorkerBusy):
            scheduler.submit("rejected", "search", {"name": "rejected"}, 10,
                             scheduling=token(generation=2))
        assert scheduler.scopes[("search", None)]["latest"] == 1
        assert not context.cancelled.is_set()
        release.set()
        wait_until(lambda: not scheduler.pending)
        scheduler.submit("retried", "search", {"name": "retried"}, 10,
                         scheduling=token(generation=2))
    finally:
        release.set()
        scheduler.finish()
    assert calls == ["owner", "accepted", "retried"]


def test_default_64_business_slots_and_bytes_leave_eight_control_slots():
    entered = queue.Queue()
    release = threading.Event()
    output = GatedOutput()

    def dispatch(method, params):
        entered.put(method)
        assert release.wait(10)
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    methods = ["search", "preview", "health", "annotate", "jobs"]
    try:
        for index in range(64):
            scheduler.submit(f"work-{index}", methods[index % 5], {}, 262144)
            if index < 5:
                assert entered.get(timeout=2) == methods[index]
        assert scheduler.pending_bytes == 16777216
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "health", {}, 1)
        for generation in range(1, 9):
            scheduler.submit(f"cancel-{generation}", "cancel_request", token(generation=generation), 4096)
        assert output.flushing.wait(2)
        assert len(scheduler.pending) == 72
        assert len(scheduler.control_pending) == 8
        assert scheduler.pending_bytes == 16777216
        with pytest.raises(WorkerBusy):
            scheduler.submit("control-overflow", "cancel_request", token(generation=9), 10)
        assert scheduler.scopes[("search", None)]["cancelled"] == 8
    finally:
        release.set()
        output.release.set()
        scheduler.finish()
    assert not scheduler.pending and not scheduler.control_pending


def test_completed_contexts_remain_bounded_and_old_tokens_stay_dead():
    output = OutputPipe()
    scheduler = RequestScheduler(lambda method, params: {}, output, desktop_worker.encode_response)
    try:
        for generation in range(1, 101):
            for scope, method in SCOPES.items():
                request_id = f"{scope}-{generation}"
                scheduler.submit(request_id, method, {}, 10, scheduling=token(scope, generation))
                assert output.receive()["id"] == request_id
                wait_until(lambda: not scheduler.pending)
            assert not scheduler.contexts
            assert set(scheduler.scopes) == {(scope, None) for scope in SCOPES}
            assert sum(state["context"] is not None for state in scheduler.scopes.values()) == len(SCOPES)
        scheduler.submit("old-cancel", "cancel_request", token(generation=1), 10)
        assert output.receive()["result"]["status"] == "not_found"
        assert not scheduler.scopes[("search", None)]["context"].cancelled.is_set()
        with pytest.raises(RequestCancelled):
            scheduler.submit("old-request", "search", {}, 10, scheduling=token(generation=99))
        scheduler.submit("latest-cancel", "cancel_request", token(generation=100), 10)
        assert output.receive()["result"]["status"] == "committed"
    finally:
        scheduler.finish()


@pytest.mark.parametrize("invalid", [None, False, {}, {"scope": []}, token(generation=1.0),
                                    token(generation=-1), token(generation=2**53),
                                    token("preview", 1), token("reference_preview", 1), {**token(), "extra": 1}])
def test_invalid_wire_scheduling_is_recoverable_without_advancing_scope(invalid):
    calls = []
    service = type("ReviewService", (), {
        "dispatch": staticmethod(lambda method, params: calls.append(method) or {})})()
    output = io.StringIO()
    frames = [
        {"version": 1, "id": "invalid", "method": "search", "scheduling": invalid},
        {"version": 1, "id": "valid", "method": "search", "scheduling": token()},
    ]
    payload = "".join(json.dumps(frame) + "\n" for frame in frames).encode()
    desktop_worker.serve(io.BytesIO(payload), output, service)
    responses = {response["id"]: response for response in map(json.loads, output.getvalue().splitlines())}
    assert responses["invalid"]["error"]["code"] == "ValueError"
    assert "result" in responses["valid"]
    assert calls == ["search"]


def test_commit_cancel_race_and_actual_thread_context_isolation():
    for iteration in range(100):
        context = RequestContext()
        context.start()
        barrier = threading.Barrier(3)
        outcomes = {}

        def publish():
            with request_context(context):
                barrier.wait(timeout=2)
                try:
                    commit()
                    outcomes["commit"] = "committed"
                except RequestCancelled:
                    outcomes["commit"] = "cancelled"

        def cancel():
            barrier.wait(timeout=2)
            outcomes["cancel"] = context.cancel()
            checkpoint()
            outcomes["isolated"] = True

        publishers = [threading.Thread(target=publish), threading.Thread(target=cancel)]
        for publisher in publishers:
            publisher.start()
        barrier.wait(timeout=2)
        for publisher in publishers:
            publisher.join(timeout=2)
            assert not publisher.is_alive()
        assert outcomes["isolated"]
        assert (outcomes["commit"], outcomes["cancel"]) in {
            ("committed", "committed"), ("cancelled", "requested")}, iteration


@pytest.mark.parametrize("preparation", ["model_loading", "filters_before_translation"])
def test_search_does_not_enter_a_new_model_after_preparation_is_cancelled(service, monkeypatch, preparation):
    context = RequestContext()
    model_calls = []
    if preparation == "model_loading":
        original_models = service.models
        original_embed = service.runtime.embed_text

        def models():
            runtime = original_models()
            context.cancel()
            return runtime

        def embed(text):
            model_calls.append("embed_text")
            return original_embed(text)

        monkeypatch.setattr(service, "models", models)
        monkeypatch.setattr(service.runtime, "embed_text", embed)
        query = "door"
    else:
        original_filters = service._filters

        def filters(options):
            result = original_filters(options)
            context.cancel()
            return result

        def translate(text):
            model_calls.append("translate")
            return {"translated": "metal door"}

        monkeypatch.setattr(service, "_filters", filters)
        monkeypatch.setattr(service, "translate", translate)
        query = "\u91d1\u5c5e\u95e8"
    with request_context(context), pytest.raises(RequestCancelled):
        service.search(query, mode="semantic")
    assert not service.search_sessions.snapshots
    assert not model_calls, f"cancelled during {preparation}, but entered {model_calls}"


@pytest.mark.parametrize("tail", [b"", b'{"version":1,"id":"partial"'])
def test_eof_drains_cancellation_errors_once_without_dispatching_pruned_work(monkeypatch, tail):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def dispatch(method, params):
        calls.append(params["name"])
        entered.set()
        assert release.wait(10)
        return {}

    output = OutputPipe()
    server = ObservedServer(monkeypatch, dispatch, output)
    try:
        server.input.send("owner", "search", {"name": "owner"})
        assert entered.wait(2)
        server.input.send("pruned", "search", {"name": "pruned"}, scheduling=token())
        server.input.send("cancel", "cancel_request", token())
        received = [output.receive(), output.receive()]
        server.input.frames.put(tail)
        assert server.thread.is_alive()
    finally:
        release.set()
        server.finish()
    received.extend(list(output.frames.queue))
    assert calls == ["owner"]
    assert len([response for response in received if response["id"] == "pruned"]) == 1
    assert next(response for response in received if response["id"] == "pruned")["error"]["code"] == "RequestCancelled"
    assert next(response for response in received if response["id"] == "cancel")["result"]["status"] == "cancelled"


def test_urgent_capacity_covers_all_ledgers_and_fatal_slot_at_eof():
    output = GatedOutput()

    def dispatch(method, params):
        if not params.get("flush_owner"):
            raise RequestCancelled()
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    methods = ["search", "preview", "health", "annotate", "jobs"]
    errors = []

    def finish():
        try:
            scheduler.finish()
        except BaseException as error:
            errors.append(error)

    finisher = threading.Thread(target=finish, daemon=True)
    try:
        scheduler.submit("flush-owner", "health", {"flush_owner": True}, 10)
        assert output.flushing.wait(2)
        for index in range(63):
            scheduler.submit(f"business-{index}", methods[index % len(methods)], {}, 10)
        wait_until(lambda: scheduler.urgent_responses.qsize() == 63)
        for index in range(8):
            scheduler.submit(f"control-{index}", "cancel_request", token(generation=index + 1), 10)
            scheduler.reject(f"rejected-{index}", ValueError("rejected"))
        scheduler.reject(None, DuplicateRequestId("fatal"))
        assert scheduler.urgent_responses.maxsize == 81
        assert scheduler.urgent_responses.qsize() == 80
        assert len(scheduler.pending) == 80
        assert scheduler.pending_bytes == 640
        assert len(scheduler.control_pending) == len(scheduler.rejected_pending) == 8
        assert not scheduler.failed.is_set()
        finisher.start()
        assert scheduler.writer_closing.wait(2)
        assert scheduler.writer.is_alive()
    finally:
        output.release.set()
        if finisher.ident is None:
            finisher.start()
        finisher.join(timeout=3)
    assert not finisher.is_alive() and not errors
    frames = list(output.frames.queue)
    assert len(frames) == 81
    assert len({frame["id"] for frame in frames}) == 81
    assert not scheduler.pending and not scheduler.rejected_pending and not scheduler.control_pending
    assert scheduler.pending_bytes == 0
    assert scheduler.urgent_responses.empty() and scheduler.responses.empty()


def test_writer_selects_one_business_after_each_eight_urgent_responses():
    output = GatedOutput()
    scheduler = RequestScheduler(lambda method, params: {}, output, desktop_worker.encode_response)
    try:
        scheduler.submit("flush-owner", "health", {}, 10)
        assert output.flushing.wait(2)
        for index in range(8):
            scheduler.submit(f"business-{index}", "health", {}, 10)
        wait_until(lambda: scheduler.responses.qsize() == 8)
        for index in range(8):
            scheduler.submit(f"control-{index}", "worker_capabilities", {}, 10)
        for index in range(8):
            scheduler.reject(f"rejected-{index}", ValueError("rejected"))
        assert scheduler.urgent_responses.qsize() == 16
    finally:
        output.release.set()
        scheduler.finish()
    identifiers = [response["id"] for response in list(output.frames.queue)]
    assert identifiers == [
        "flush-owner", *[f"control-{index}" for index in range(8)], "business-0",
        *[f"rejected-{index}" for index in range(8)], *[f"business-{index}" for index in range(1, 8)],
    ]


def test_rejection_ledger_does_not_borrow_business_bytes_or_control_capacity():
    output = GatedOutput()
    scheduler = RequestScheduler(lambda method, params: {}, output, desktop_worker.encode_response,
                                 max_in_flight=1, max_request_bytes=10)
    try:
        for index in range(8):
            scheduler.reject(f"rejected-{index}", ValueError("rejected"))
        assert output.flushing.wait(2)
        assert scheduler.pending_bytes == 0
        scheduler.submit("business", "health", {}, 10)
        for index in range(8):
            scheduler.submit(f"control-{index}", "worker_capabilities", {}, 10)
        assert len(scheduler.pending) == 17
        assert scheduler.pending_bytes == 10
        assert all(scheduler.pending[request_id] == 0 for request_id in scheduler.rejected_pending)
        with pytest.raises(WorkerBusy):
            scheduler.submit("business-overflow", "health", {}, 1)
        with pytest.raises(RuntimeError, match="unacknowledged rejected"):
            scheduler.reject("rejection-overflow", ValueError("rejected"))
        assert "rejection-overflow" not in scheduler.pending
        assert not scheduler.failed.is_set()
    finally:
        output.release.set()
        scheduler.finish()
    assert not scheduler.pending and not scheduler.rejected_pending and not scheduler.control_pending
    assert scheduler.pending_bytes == 0


def test_wire_rejection_overflow_stops_intake_and_drains_accepted_work(monkeypatch):
    output = GatedOutput()
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def dispatch(method, params):
        calls.append(method)
        entered.set()
        assert release.wait(10)
        return {}

    server = ObservedServer(monkeypatch, dispatch, output)
    try:
        server.input.send("accepted", "search")
        assert entered.wait(2)
        for index in range(8):
            server.input.send(f"invalid-{index}", "search", scheduling=token(generation=True))
        assert output.flushing.wait(2)
        wait_until(lambda: len(server.scheduler.rejected_pending) == 8)
        server.input.send("overflow", "search", scheduling=token(generation=True))
        wait_until(lambda: server.scheduler.closed)
        server.input.send("after-overflow", "annotate")
        assert len(server.scheduler.pending) == 9
        assert server.scheduler.pending_bytes > 0
        assert not server.scheduler.failed.is_set()
        assert server.thread.is_alive()
    finally:
        release.set()
        output.release.set()
        server.finish(expected_error=RuntimeError)
    assert "unacknowledged rejected" in str(server.errors[0])
    assert calls == ["search"]
    identifiers = [response["id"] for response in list(output.frames.queue)]
    assert set(identifiers) == {"accepted", *[f"invalid-{index}" for index in range(8)]}
    assert len(identifiers) == 9


def test_uncorrelated_rejections_cannot_consume_more_than_one_fatal_slot(monkeypatch):
    output = GatedOutput()
    server = ObservedServer(monkeypatch, lambda method, params: {}, output)
    try:
        server.input.send("flush-owner", "health")
        assert output.flushing.wait(2)
        server.input.send(None, "health")
        server.input.send(None, "health")
        server.input.send("cancel-victim", "cancel_request", token("preview"))
        wait_until(lambda: server.scheduler.closed or server.scheduler.scopes[("preview", None)]["cancelled"] == 1)
        urgent_count = server.scheduler.urgent_responses.qsize()
        stopped_after_uncorrelated_error = server.scheduler.closed
    finally:
        output.release.set()
        server.finish()
    assert stopped_after_uncorrelated_error and urgent_count == 1, (
        f"one-fatal-slot invariant bypassed: closed={stopped_after_uncorrelated_error}, "
        f"urgent_count={urgent_count}; uncorrelated errors have no rejection-ledger charge"
    )


def test_null_error_flood_cannot_steal_an_admitted_cancellation_completion_slot(monkeypatch):
    output = GatedOutput()
    entered = threading.Event()
    release = threading.Event()

    def dispatch(method, params):
        if params.get("victim"):
            entered.set()
            assert release.wait(10)
            checkpoint()
        if params.get("error"):
            raise RequestCancelled()
        return {}

    server = ObservedServer(monkeypatch, dispatch, output)
    failure = None
    try:
        server.input.send("victim", "preview", {"victim": True}, scheduling=token("preview"))
        assert entered.wait(2)
        server.input.send("flush-owner", "health")
        assert output.flushing.wait(2)
        methods = ["search", "health", "annotate", "jobs"]
        for index in range(62):
            server.input.send(f"error-{index}", methods[index % len(methods)], {"error": True})
        wait_until(lambda: server.scheduler.urgent_responses.qsize() == 62)
        server.input.send("cancel-victim", "cancel_request", token("preview"))
        for index in range(7):
            server.input.send(f"control-{index}", "worker_capabilities")
        for index in range(8):
            server.input.send(f"invalid-{index}", "search", scheduling=token(generation=True))
        wait_until(lambda: server.scheduler.urgent_responses.qsize() == 78)
        assert len(server.scheduler.pending) == 80
        assert len(server.scheduler.control_pending) == len(server.scheduler.rejected_pending) == 8
        for index in range(3):
            server.input.send(None, "health")
        wait_until(lambda: server.scheduler.closed or server.scheduler.urgent_responses.qsize() == 81)
        release.set()
        wait_until(lambda: server.scheduler.failed.is_set() or server.scheduler.writer_closing.is_set())
        failure = server.scheduler.failure
    finally:
        release.set()
        output.release.set()
        server.input.frames.put(b"")
        server.thread.join(timeout=3)
        assert not server.thread.is_alive()
        assert not server.scheduler.writer.is_alive()
        assert not any(executor.is_alive() for executor in server.scheduler.executors)
    assert failure is None, (
        f"three untracked null errors stole admitted completion capacity: {failure}; "
        f"only {output.frames.qsize()} frames flushed, pending={len(server.scheduler.pending)}"
    )
    assert not server.scheduler.pending
    frames = list(output.frames.queue)
    assert len(frames) == 81
    assert next(frame for frame in frames if frame["id"] == "victim")["error"]["code"] == "RequestCancelled"


def test_review_preview_success_does_not_wait_for_stderr_eof(monkeypatch):
    from sfx_model_kit import preview_cancellation

    original_popen = subprocess.Popen
    children = []
    errors = []
    readers = []
    read_descriptor, write_descriptor = os.pipe()
    baseline_threads = set(threading.enumerate())

    def launch(command, **kwargs):
        kwargs["stderr"] = write_descriptor
        child = original_popen(command, **kwargs)
        child.stderr = os.fdopen(read_descriptor, "rb", buffering=0)
        readers.append(child.stderr)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)

    def run():
        try:
            preview_cancellation.run_ffmpeg([sys.executable, "-B", "-c", "import os; os.write(2, b'finished')"])
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        thread.join(timeout=3)
        assert not thread.is_alive(), "successful owned child waited for another stderr writer"
        assert not errors
        assert len(children) == 1 and children[0].poll() == 0
        assert children[0].stderr.closed
        os.fstat(write_descriptor)
    finally:
        os.close(write_descriptor)
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)
        thread.join(timeout=2)
        if not readers:
            os.close(read_descriptor)
    assert not (set(threading.enumerate()) - baseline_threads)


@pytest.mark.parametrize("ending", ["cancel_during_launch", "timeout_during_flood"])
def test_review_preview_reaps_process_at_launch_and_busy_drain_boundaries(monkeypatch, ending):
    from sfx_model_kit import preview_cancellation

    original_popen = subprocess.Popen
    children = []
    context = RequestContext()
    context.start()
    baseline_threads = set(threading.enumerate())

    def launch(command, **kwargs):
        child = original_popen(command, **kwargs)
        children.append(child)
        if ending == "cancel_during_launch":
            context.cancel()
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    monkeypatch.setattr(preview_cancellation, "DECODE_TIMEOUT_SECONDS", 1)
    program = "import os\nwhile True:\n os.write(2, b'x' * 8192)"
    expected_error = RequestCancelled if ending == "cancel_during_launch" else subprocess.TimeoutExpired
    try:
        with request_context(context), pytest.raises(expected_error) as caught:
            preview_cancellation.run_ffmpeg([sys.executable, "-B", "-c", program])
        assert len(children) == 1 and children[0].poll() is not None
        assert children[0].stderr.closed
        if ending == "timeout_during_flood":
            assert len(caught.value.stderr) == preview_cancellation.STDERR_BYTES
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)
        context.finish()
    assert not (set(threading.enumerate()) - baseline_threads)

import threading

import pytest

from sfx_model_kit import desktop_worker
from sfx_model_kit.request_scheduler import RequestScheduler, WorkerBusy
from test_worker_scheduling import OutputPipe


def token(scope="search", generation=1):
    return {"scope": scope, "generation": generation}


def test_cancel_before_admission_is_permanent_and_scope_local():
    output = OutputPipe()
    calls = []
    scheduler = RequestScheduler(lambda method, params: calls.append(params) or {}, output, desktop_worker.encode_response)
    try:
        scheduler.submit("cancel", "cancel_request", token(generation=2), 10)
        assert output.receive()["result"]["status"] == "not_found"
        for generation in (1, 2):
            with pytest.raises(Exception) as caught:
                scheduler.submit(str(generation), "search", {}, 10, scheduling=token(generation=generation))
            assert type(caught.value).__name__ == "RequestCancelled"
        scheduler.submit("other", "search", {}, 10, scheduling=token("batch"))
        assert output.receive()["id"] == "other"
        scheduler.submit("new", "search", {}, 10, scheduling=token(generation=3))
        assert output.receive()["id"] == "new"
        with pytest.raises(Exception) as caught:
            scheduler.submit("duplicate-generation", "search", {}, 10, scheduling=token(generation=3))
        assert type(caught.value).__name__ == "RequestCancelled"
        assert len(calls) == 2
    finally:
        scheduler.finish()


def test_cancel_uses_reserved_capacity_and_skips_queued_dispatch():
    release = threading.Event()
    entered = threading.Event()
    output = OutputPipe()
    calls = []

    def dispatch(method, params):
        calls.append(params["query"])
        entered.set()
        assert release.wait(5)
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response, max_in_flight=2, max_request_bytes=20)
    try:
        scheduler.submit("running", "search", {"query": "hold"}, 10)
        assert entered.wait(2)
        scheduler.submit("queued", "search", {"query": "skip"}, 10, scheduling=token())
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "health", {}, 1)
        scheduler.submit("cancel", "cancel_request", token(), 10)
        frames = {output.receive()["id"]: None}
        response = output.receive()
        frames[response["id"]] = response
        assert set(frames) == {"queued", "cancel"}
        assert calls == ["hold"]
    finally:
        release.set()
        scheduler.finish()


def test_running_cancel_is_cooperative_and_old_cancel_cannot_cancel_new():
    from sfx_model_kit.request_context import checkpoint

    release = threading.Event()
    entered = threading.Event()
    output = OutputPipe()
    published = []

    def dispatch(method, params):
        if params["query"] == "old":
            entered.set()
            assert release.wait(5)
        checkpoint()
        published.append(params["query"])
        return {}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    try:
        scheduler.submit("old", "search", {"query": "old"}, 10, scheduling=token())
        assert entered.wait(2)
        scheduler.submit("new", "search", {"query": "new"}, 10, scheduling=token(generation=2))
        scheduler.submit("cancel-old", "cancel_request", token(), 10)
        assert output.receive()["result"]["status"] == "requested"
        release.set()
        responses = {response["id"]: response for response in (output.receive(), output.receive())}
        assert responses["old"]["error"]["code"] == "RequestCancelled"
        assert "result" in responses["new"]
        assert published == ["new"]
    finally:
        release.set()
        scheduler.finish()


def test_foreground_query_overtakes_batch_but_batch_has_bounded_fairness():
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def dispatch(method, params):
        calls.append(params["query"])
        if params["query"] == "running":
            entered.set()
            assert release.wait(5)
        return {}

    scheduler = RequestScheduler(dispatch, OutputPipe(), desktop_worker.encode_response)
    try:
        scheduler.submit("running", "search", {"query": "running"}, 10)
        assert entered.wait(2)
        scheduler.submit("background", "search", {"query": "background"}, 10, scheduling=token("batch"))
        for index in range(10):
            scheduler.submit(str(index), "search", {"query": f"foreground-{index}"}, 10)
    finally:
        release.set()
        scheduler.finish()
    assert calls[1] == "foreground-0"
    assert 2 <= calls.index("background") <= 9


@pytest.mark.parametrize("scheduling", [False, {}, {"scope": "other", "generation": 1}, token(generation=True), token(generation=0), token(generation=2**53), {**token(), "priority": 9}])
def test_invalid_scheduling_never_dispatches(scheduling):
    calls = []
    scheduler = RequestScheduler(lambda method, params: calls.append(method), OutputPipe(), desktop_worker.encode_response)
    try:
        with pytest.raises(ValueError):
            scheduler.submit("invalid", "search", {}, 10, scheduling=scheduling)
        assert not calls
    finally:
        scheduler.finish()


def test_non_cancellable_mutations_reject_scheduling():
    scheduler = RequestScheduler(lambda method, params: {}, OutputPipe(), desktop_worker.encode_response)
    try:
        with pytest.raises(ValueError):
            scheduler.submit("mutation", "annotate", {}, 10, scheduling=token())
    finally:
        scheduler.finish()


def test_commit_cancel_is_atomic_and_context_is_thread_local():
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, checkpoint, commit, request_context

    cancelled = RequestContext()
    assert cancelled.cancel() == "cancelled"
    with request_context(cancelled), pytest.raises(RequestCancelled):
        commit()
    checkpoint()
    committed = RequestContext()
    committed.start()
    with request_context(committed):
        commit()
        assert committed.cancel() == "committed"
        checkpoint()
    committed.finish()
    assert committed.cancel() == "committed"


def test_cancel_after_publication_reports_committed_without_rewriting_result():
    from sfx_model_kit.request_context import commit

    entered = threading.Event()
    release = threading.Event()
    output = OutputPipe()

    def dispatch(method, params):
        commit()
        entered.set()
        assert release.wait(5)
        return {"saved": True}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    try:
        scheduler.submit("published", "search", {}, 10, scheduling=token())
        assert entered.wait(2)
        scheduler.submit("late-cancel", "cancel_request", token(), 10)
        assert output.receive()["result"]["status"] == "committed"
        release.set()
        assert output.receive()["result"] == {"saved": True}
    finally:
        release.set()
        scheduler.finish()


def test_rejected_new_generation_does_not_cancel_accepted_work():
    from sfx_model_kit.request_context import checkpoint

    entered = threading.Event()
    release = threading.Event()
    output = OutputPipe()

    def dispatch(method, params):
        entered.set()
        assert release.wait(5)
        checkpoint()
        return {"valid": True}

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response, max_in_flight=1)
    try:
        scheduler.submit("first", "search", {}, 10, scheduling=token())
        assert entered.wait(2)
        with pytest.raises(WorkerBusy):
            scheduler.submit("rejected", "search", {}, 10, scheduling=token(generation=2))
        release.set()
        assert output.receive()["result"] == {"valid": True}
    finally:
        release.set()
        scheduler.finish()


def test_control_capacity_stays_reserved_until_response_flush():
    release = threading.Event()
    flushing = threading.Event()

    class SlowOutput(OutputPipe):
        def flush(self):
            flushing.set()
            assert release.wait(5)

    scheduler = RequestScheduler(lambda method, params: {}, SlowOutput(), desktop_worker.encode_response)
    try:
        for index in range(8):
            scheduler.submit(str(index), "cancel_request", token(generation=index + 1), 10)
        assert flushing.wait(2)
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "cancel_request", token(generation=9), 10)
        assert len(scheduler.control_pending) == 8
        assert scheduler.pending_bytes == 0
    finally:
        release.set()
        scheduler.finish()
    assert not scheduler.pending and not scheduler.control_pending


def test_wire_cancellation_bypasses_blocked_business_control_lane():
    import json
    from test_worker_scheduling import BlockingService, RunningServer

    service = BlockingService("jobs")
    server = RunningServer(service)
    try:
        server.input.send("hold", "jobs")
        assert service.entered.wait(2)
        server.input.send("cancel", "cancel_request", token())
        assert server.output.receive()["result"]["status"] == "not_found"
        server.input.frames.put((json.dumps({"version": 1, "id": "stale", "method": "search", "params": {}, "scheduling": token()}) + "\n").encode())
        assert server.output.receive()["error"]["code"] == "RequestCancelled"
        assert [method for method, owner in service.calls] == ["jobs"]
    finally:
        service.release.set()
        server.close()

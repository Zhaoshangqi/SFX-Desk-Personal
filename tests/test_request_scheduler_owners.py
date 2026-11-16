import json
import queue
import threading
import time

import pytest

from sfx_model_kit import desktop_worker
from sfx_model_kit.request_context import RequestCancelled, checkpoint, commit
from sfx_model_kit.request_scheduler import RequestScheduler, SCOPES, WorkerBusy
from test_worker_scheduling import OutputPipe, RunningServer


MAX_GENERATION = 9_007_199_254_740_991


def owner_token(owner="column-a", generation=1, scope="search"):
    token = {"scope": scope, "generation": generation}
    if owner is not None:
        token["owner"] = owner
    return token


def wait_until(predicate):
    deadline = time.monotonic() + 3
    sleeper = threading.Event()
    while not predicate():
        assert time.monotonic() < deadline, "owner scheduler did not reach the expected state"
        sleeper.wait(0.002)


class OwnerScheduler:
    def __init__(self, **limits):
        self.output = OutputPipe()
        self.entered = queue.Queue()
        self.release = threading.Event()
        self.calls = []
        self.published = []
        self.scheduler = RequestScheduler(self.dispatch, self.output, desktop_worker.encode_response, **limits)

    def dispatch(self, method, params):
        name = params["name"]
        self.calls.append(name)
        if params.get("commit"):
            commit()
        if params.get("block"):
            self.entered.put(name)
            assert self.release.wait(10), "owner execution gate was not released"
        checkpoint()
        self.published.append(name)
        return {"name": name}

    def submit(self, name, scheduling=None, method="search", **params):
        self.scheduler.submit(name, method, {"name": name, **params}, 10, scheduling=scheduling)

    def cancel(self, name, scheduling):
        self.scheduler.submit(name, "cancel_request", scheduling, 10)

    def receive(self, count=1):
        responses = [self.output.receive() for index in range(count)]
        assert len({response["id"] for response in responses}) == count
        return {response["id"]: response for response in responses}

    def wait_idle(self):
        wait_until(lambda: not self.scheduler.pending)


@pytest.fixture
def owner_scheduler():
    harnesses = []

    def create(**limits):
        harness = OwnerScheduler(**limits)
        harnesses.append(harness)
        return harness

    yield create
    for harness in harnesses:
        harness.release.set()
        harness.scheduler.finish()
        assert not harness.scheduler.pending
        assert not harness.scheduler.contexts
        assert not harness.scheduler.control_pending
        assert not harness.scheduler.rejected_pending
        assert harness.scheduler.pending_bytes == 0
        assert not harness.scheduler.writer.is_alive()
        assert not any(executor.is_alive() for executor in harness.scheduler.executors)


@pytest.mark.parametrize("owner", ["a", "Z", "0", "_", "-", "Owner_09-X", "a" * 64])
@pytest.mark.parametrize("scope", SCOPES)
def test_valid_owner_tokens_preserve_exact_owner_and_max_generation(owner_scheduler, owner, scope):
    harness = owner_scheduler()
    scheduling = owner_token(owner, MAX_GENERATION, scope)
    harness.submit("valid", scheduling, method=SCOPES[scope])
    assert harness.receive()["valid"]["result"] == {"name": "valid"}
    harness.wait_idle()
    harness.cancel("cancel-valid", scheduling)
    assert harness.receive()["cancel-valid"]["result"] == {**scheduling, "status": "committed"}
    with pytest.raises(RequestCancelled):
        harness.submit("duplicate", scheduling, method=SCOPES[scope])


INVALID_TOKENS = [
    {**owner_token(), "owner": invalid}
    for invalid in (None, False, 1, 1.5, [], {}, "", "a" * 65, " a", "a ", "a\n", "a\r",
                    "a\t", "a.b", "a/b", "a\\b", "a:b", "a\x00", "\u00e9", "\u5168", "\uff21")
] + [
    owner_token(generation=invalid) for invalid in (None, True, "1", 1.0, 0, -1, 2**53)
] + [
    owner_token(scope=invalid) for invalid in (None, [], "Search", "search ", "owner-search")
] + [{**owner_token(), "priority": 1}, {"scope": "search", "owner": "column-a"},
     {"generation": 1, "owner": "column-a"}, {}, False, []]


@pytest.mark.parametrize("scheduling", INVALID_TOKENS)
@pytest.mark.parametrize("operation", ["admission", "cancellation"])
def test_invalid_owner_tokens_never_allocate_or_dispatch(owner_scheduler, scheduling, operation):
    harness = owner_scheduler()
    before = dict(harness.scheduler.scopes)
    with pytest.raises(ValueError):
        if operation == "admission":
            harness.submit("invalid", scheduling)
        else:
            harness.cancel("invalid", scheduling)
    assert harness.scheduler.scopes == before
    assert not harness.scheduler.pending
    assert not harness.calls


@pytest.mark.parametrize("method,scope", [("annotate", "search"), ("preview", "search"),
                                         ("search", "preview"), ("search", "reference_preview")])
def test_owner_tokens_do_not_expand_scope_method_contract(owner_scheduler, method, scope):
    harness = owner_scheduler()
    with pytest.raises(ValueError):
        harness.submit("invalid-method", owner_token(scope=scope), method=method)
    assert not harness.calls
    assert len(harness.scheduler.scopes) == len(SCOPES)


def test_owner_capability_is_additive_to_legacy_scheduling(owner_scheduler):
    harness = owner_scheduler()
    harness.scheduler.submit("capabilities", "worker_capabilities", {}, 10)
    result = harness.receive()["capabilities"]["result"]
    assert result == {"multiplexVersion": 2, "schedulingVersion": 1, "schedulingOwnerVersion": 1,
                      "maxInFlight": 64, "maxControlInFlight": 8,
                      "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail", "audition"]}
    assert not harness.calls


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize("other_generation", [1, 20, 21])
def test_other_owner_admission_does_not_cancel_running_work(owner_scheduler, scope, other_generation):
    harness = owner_scheduler()
    method = SCOPES[scope]
    harness.submit("running-a", owner_token("column-a", 20, scope), method, block=True)
    assert harness.entered.get(timeout=2) == "running-a"
    harness.submit("queued-b", owner_token("column-b", other_generation, scope), method)
    assert not harness.scheduler.contexts["running-a"][1].cancelled.is_set()
    harness.release.set()
    responses = harness.receive(2)
    assert all("result" in response for response in responses.values())
    assert harness.published == ["running-a", "queued-b"]


@pytest.mark.parametrize("scope", SCOPES)
def test_same_owner_newer_cancels_running_and_queued_older_work(owner_scheduler, scope):
    harness = owner_scheduler()
    method = SCOPES[scope]
    harness.submit("running", owner_token(generation=1, scope=scope), method, block=True)
    assert harness.entered.get(timeout=2) == "running"
    harness.submit("queued", owner_token(generation=2, scope=scope), method)
    harness.submit("newest", owner_token(generation=3, scope=scope), method)
    assert harness.receive()["queued"]["error"]["code"] == "RequestCancelled"
    assert harness.scheduler.contexts["running"][1].cancelled.is_set()
    harness.release.set()
    responses = harness.receive(2)
    assert responses["running"]["error"]["code"] == "RequestCancelled"
    assert responses["newest"]["result"] == {"name": "newest"}
    assert harness.calls == ["running", "newest"]
    assert harness.published == ["newest"]


@pytest.mark.parametrize("running_owner,queued_owner", [("column-a", "column-b"), ("column-b", "column-a")])
def test_explicit_cancel_b_cannot_cancel_a(owner_scheduler, running_owner, queued_owner):
    harness = owner_scheduler()
    harness.submit("running", owner_token(running_owner, 1), block=True)
    assert harness.entered.get(timeout=2) == "running"
    harness.submit("queued", owner_token(queued_owner, 1))
    harness.cancel("cancel-b", owner_token("column-b", 1))
    if running_owner == "column-a":
        responses = harness.receive(2)
        assert responses["queued"]["error"]["code"] == "RequestCancelled"
        assert responses["cancel-b"]["result"] == {**owner_token("column-b"), "status": "cancelled"}
        assert not harness.scheduler.contexts["running"][1].cancelled.is_set()
        harness.release.set()
        assert harness.receive()["running"]["result"] == {"name": "running"}
    else:
        assert harness.receive()["cancel-b"]["result"]["status"] == "requested"
        assert not harness.scheduler.contexts["queued"][1].cancelled.is_set()
        harness.release.set()
        responses = harness.receive(2)
        assert responses["running"]["error"]["code"] == "RequestCancelled"
        assert responses["queued"]["result"] == {"name": "queued"}


@pytest.mark.parametrize("running_owner,other_owner", [(None, "legacy"), ("legacy", None), ("Owner", "owner")])
def test_legacy_and_case_distinct_owners_are_isolated(owner_scheduler, running_owner, other_owner):
    harness = owner_scheduler()
    harness.submit("running", owner_token(running_owner, 10), block=True)
    assert harness.entered.get(timeout=2) == "running"
    harness.cancel("cancel-other", owner_token(other_owner, 20))
    assert harness.receive()["cancel-other"]["result"] == {
        **owner_token(other_owner, 20), "status": "not_found"}
    assert not harness.scheduler.contexts["running"][1].cancelled.is_set()
    harness.submit("other", owner_token(other_owner, 21))
    harness.release.set()
    assert all("result" in response for response in harness.receive(2).values())


def test_owner_cancel_before_admission_keeps_highest_watermark(owner_scheduler):
    harness = owner_scheduler()
    for generation in (10, 3):
        harness.cancel(f"cancel-{generation}", owner_token(generation=generation))
        assert harness.receive()[f"cancel-{generation}"]["result"]["status"] == "not_found"
    for generation in (1, 3, 9, 10):
        with pytest.raises(RequestCancelled):
            harness.submit(f"late-{generation}", owner_token(generation=generation))
    harness.submit("other", owner_token("column-b", 1))
    harness.submit("newer", owner_token(generation=11))
    assert all("result" in response for response in harness.receive(2).values())
    harness.wait_idle()
    harness.cancel("late-cancel", owner_token(generation=10))
    assert harness.receive()["late-cancel"]["result"]["status"] == "not_found"
    with pytest.raises(RequestCancelled):
        harness.submit("duplicate", owner_token(generation=11))
    harness.submit("later-other", owner_token("column-b", 2))
    assert harness.receive()["later-other"]["result"] == {"name": "later-other"}


def test_out_of_order_admission_and_old_cancellation_are_owner_local(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("running", owner_token(generation=10), block=True)
    assert harness.entered.get(timeout=2) == "running"
    for generation in (9, 10):
        with pytest.raises(RequestCancelled):
            harness.submit(f"stale-{generation}", owner_token(generation=generation))
    harness.submit("other", owner_token("column-b", 1))
    harness.cancel("old-cancel", owner_token(generation=9))
    assert harness.receive()["old-cancel"]["result"]["status"] == "not_found"
    assert not harness.scheduler.contexts["running"][1].cancelled.is_set()
    assert not harness.scheduler.contexts["other"][1].cancelled.is_set()
    harness.release.set()
    assert all("result" in response for response in harness.receive(2).values())


def test_same_owner_different_scopes_keep_independent_watermarks(owner_scheduler):
    harness = owner_scheduler()
    harness.cancel("cancel-search", owner_token(generation=MAX_GENERATION))
    assert harness.receive()["cancel-search"]["result"]["status"] == "not_found"
    for scope in ("batch", "preview", "reference_preview"):
        harness.submit(scope, owner_token(scope=scope), SCOPES[scope])
        assert harness.receive()[scope]["result"] == {"name": scope}
    with pytest.raises(RequestCancelled):
        harness.submit("search", owner_token(generation=MAX_GENERATION))


@pytest.mark.parametrize("budget", ["slots", "bytes", "lane"])
def test_pressure_rejection_neither_allocates_owner_nor_supersedes_accepted_work(owner_scheduler, budget):
    limits = {"slots": {"max_in_flight": 2}, "bytes": {"max_request_bytes": 20},
              "lane": {"max_lane_pending": 1}}[budget]
    harness = owner_scheduler(**limits)
    harness.submit("blocker", block=True)
    assert harness.entered.get(timeout=2) == "blocker"
    harness.submit("accepted", owner_token())
    before = {domain: dict(state) for domain, state in harness.scheduler.scopes.items()}
    for owner in ("column-a", "never-admitted"):
        with pytest.raises(WorkerBusy):
            harness.submit(f"rejected-{owner}", owner_token(owner, 2))
    assert harness.scheduler.scopes == before
    assert not harness.scheduler.contexts["accepted"][1].cancelled.is_set()
    harness.release.set()
    assert all("result" in response for response in harness.receive(2).values())
    harness.wait_idle()
    harness.submit("retry", owner_token("never-admitted", 2))
    assert harness.receive()["retry"]["result"] == {"name": "retry"}


def test_owned_queries_preserve_default_32_pending_lane_limit(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("running", owner_token("running"), block=True)
    assert harness.entered.get(timeout=2) == "running"
    for index in range(32):
        harness.submit(f"queued-{index}", owner_token(f"owner-{index}"))
    with pytest.raises(WorkerBusy):
        harness.submit("overflow", owner_token("overflow"))
    assert len(harness.scheduler.queues["query"]) == 32
    assert len(harness.scheduler.scopes) == len(SCOPES) + 33
    harness.cancel("cancel-queued", owner_token("owner-0"))
    responses = harness.receive(2)
    assert responses["queued-0"]["error"]["code"] == "RequestCancelled"
    assert responses["cancel-queued"]["result"]["status"] == "cancelled"
    harness.submit("retry-overflow", owner_token("overflow"))
    harness.release.set()
    assert all("result" in response for response in harness.receive(33).values())


def test_owned_foreground_queries_overtake_batch_with_bounded_fairness(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("blocker", block=True)
    assert harness.entered.get(timeout=2) == "blocker"
    harness.submit("batch", owner_token("batch-owner", scope="batch"))
    for index in range(10):
        harness.submit(f"foreground-{index}", owner_token(f"foreground-{index}"))
    harness.release.set()
    assert all("result" in response for response in harness.receive(12).values())
    assert harness.calls[1] == "foreground-0"
    assert 2 <= harness.calls.index("batch") <= 9


@pytest.mark.parametrize("method,scope", [("preview", "preview"), ("preview_external_reference", "reference_preview")])
def test_owned_query_does_not_wait_for_media_lane(owner_scheduler, method, scope):
    harness = owner_scheduler()
    harness.submit("media", owner_token(scope=scope), method, block=True)
    assert harness.entered.get(timeout=2) == "media"
    harness.submit("query", owner_token())
    assert harness.receive()["query"]["result"] == {"name": "query"}
    assert not harness.release.is_set()


def test_committed_context_is_retained_for_its_owner_after_other_owner_admission(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("committed", owner_token(), block=True, commit=True)
    assert harness.entered.get(timeout=2) == "committed"
    harness.submit("other", owner_token("column-b", 2))
    harness.cancel("cancel-committed", owner_token())
    assert harness.receive()["cancel-committed"]["result"]["status"] == "committed"
    assert not harness.scheduler.contexts["other"][1].cancelled.is_set()
    harness.release.set()
    assert all("result" in response for response in harness.receive(2).values())
    harness.wait_idle()
    harness.cancel("after-flush", owner_token())
    assert harness.receive()["after-flush"]["result"]["status"] == "committed"


def test_owner_admission_capacity_never_evicts_old_domains_and_reserves_legacy_scopes(owner_scheduler):
    harness = owner_scheduler()
    scopes = tuple(SCOPES)
    for index in range(1024):
        scope = scopes[index % len(scopes)]
        name = f"{scope}-{index}"
        harness.submit(name, owner_token(f"owner-{index // len(scopes)}", 5, scope), SCOPES[scope])
        assert harness.receive()[name]["result"] == {"name": name}
    harness.wait_idle()
    domains = set(harness.scheduler.scopes)
    assert len(domains) == len(SCOPES) + 1024
    assert not harness.scheduler.contexts
    assert sum(state["context"] is not None for state in harness.scheduler.scopes.values()) == 1024
    for scope, method in SCOPES.items():
        for index in range(8):
            scheduling = owner_token(f"overflow-{index}", 1, scope)
            with pytest.raises(WorkerBusy):
                harness.submit("overflow", scheduling, method)
            with pytest.raises(WorkerBusy):
                harness.cancel("overflow-cancel", scheduling)
        assert set(harness.scheduler.scopes) == domains
        assert not harness.scheduler.pending
        for owner in ("owner-0", f"owner-{(1023 - scopes.index(scope)) // len(scopes)}"):
            with pytest.raises(RequestCancelled):
                harness.submit("revival", owner_token(owner, 5, scope), method)
        harness.submit("legacy", owner_token(None, 1, scope), method)
        assert harness.receive()["legacy"]["result"] == {"name": "legacy"}
        harness.wait_idle()
    harness.cancel("existing-cancel", owner_token("owner-0", 6))
    assert harness.receive()["existing-cancel"]["result"]["status"] == "not_found"
    with pytest.raises(RequestCancelled):
        harness.submit("cancelled-late", owner_token("owner-0", 6))
    harness.submit("existing-newer", owner_token("owner-0", 7))
    assert harness.receive()["existing-newer"]["result"] == {"name": "existing-newer"}
    assert set(harness.scheduler.scopes) == domains


def test_unknown_owner_cancellation_capacity_keeps_cancel_before_admission_watermarks(owner_scheduler):
    harness = owner_scheduler()
    scopes = tuple(SCOPES)
    for offset in range(0, 1024, 8):
        for index in range(offset, offset + 8):
            scheduling = owner_token(f"owner-{index // len(scopes)}", 9, scopes[index % len(scopes)])
            harness.cancel(f"cancel-{index}", scheduling)
        responses = harness.receive(8)
        assert all(response["result"]["status"] == "not_found" for response in responses.values())
        harness.wait_idle()
    assert len(harness.scheduler.scopes) == len(SCOPES) + 1024
    assert all(state["context"] is None for state in harness.scheduler.scopes.values())
    before = {domain: dict(state) for domain, state in harness.scheduler.scopes.items()}
    with pytest.raises(WorkerBusy):
        harness.cancel("overflow-cancel", owner_token("never-admitted", 9))
    with pytest.raises(WorkerBusy):
        harness.submit("overflow-admit", owner_token("never-admitted", 10))
    assert harness.scheduler.scopes == before
    assert not harness.scheduler.pending
    for scope, method in SCOPES.items():
        for owner in ("owner-0", f"owner-{(1023 - scopes.index(scope)) // len(scopes)}"):
            for generation in (1, 9):
                with pytest.raises(RequestCancelled):
                    harness.submit("revival", owner_token(owner, generation, scope), method)
        harness.submit("newer", owner_token("owner-0", 10, scope), method)
        assert harness.receive()["newer"]["result"] == {"name": "newer"}
        harness.wait_idle()
        harness.cancel("legacy-cancel", owner_token(None, 9, scope))
        assert harness.receive()["legacy-cancel"]["result"]["status"] == "not_found"
        with pytest.raises(RequestCancelled):
            harness.submit("legacy-revival", owner_token(None, 9, scope), method)
    assert len(harness.scheduler.scopes) == len(SCOPES) + 1024


def test_wire_eof_drains_owner_cancellation_without_cancelling_another_owner():
    entered = threading.Event()
    release = threading.Event()
    published = []

    def dispatch(method, params):
        entered.set()
        assert release.wait(10)
        checkpoint()
        published.append(params["name"])
        return params

    service = type("OwnerService", (), {"dispatch": staticmethod(dispatch)})()
    server = RunningServer(service)

    def send(name, scheduling):
        request = {"version": 1, "id": name, "method": "search", "params": {"name": name},
                   "scheduling": scheduling}
        server.input.frames.put((json.dumps(request) + "\n").encode())

    try:
        send("running-a", owner_token())
        assert entered.wait(2)
        send("queued-b", owner_token("column-b"))
        server.input.send("cancel-b", "cancel_request", owner_token("column-b", 2))
        responses = [server.output.receive(), server.output.receive()]
        assert {response["id"] for response in responses} == {"queued-b", "cancel-b"}
        assert next(response for response in responses if response["id"] == "queued-b")["error"]["code"] == "RequestCancelled"
        send("late-b", owner_token("column-b"))
        assert server.output.receive()["error"]["code"] == "RequestCancelled"
        server.input.frames.put(b"")
        release.set()
        assert server.output.receive()["result"] == {"name": "running-a"}
    finally:
        release.set()
        server.close()
    assert published == ["running-a"]
    assert server.output.frames.empty()

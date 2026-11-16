import threading
import uuid

import pytest

from sfx_model_kit import request_context as context_module
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.request_scheduler import METHOD_LANES, RequestScheduler
from sfx_model_kit import desktop_worker
from sfx_model_kit.search_sessions import SearchSessions
from test_search_tree_storage_faults import storage
from test_worker_scheduling import OutputPipe


def test_tree_crud_moves_off_query_lane_without_moving_search():
    for method in ("list_search_nodes", "save_search_node", "update_search_node", "delete_search_node"):
        assert METHOD_LANES[method] == "maintenance"
    assert METHOD_LANES["search"] == "query"


@pytest.mark.parametrize("failure", [False, True])
def test_commit_action_serializes_cancel_with_the_actual_durable_outcome(failure):
    commit_action = getattr(context_module, "commit_action", None)
    assert callable(commit_action), "A durable action must share the context cancellation lock"
    context = RequestContext()
    context.start()
    entered, release, attempted, cancelled = (threading.Event() for _ in range(4))
    observed = {}

    def action():
        entered.set()
        assert release.wait(5)
        if failure:
            raise OSError("commit denied")
        observed["durable"] = True
        return "saved"

    def writer():
        with request_context(context):
            try:
                observed["result"] = commit_action(action)
            except OSError:
                observed["error"] = "denied"

    def canceller():
        attempted.set()
        observed["cancel"] = context.cancel()
        cancelled.set()

    worker = threading.Thread(target=writer)
    cancellation = threading.Thread(target=canceller)
    worker.start()
    try:
        assert entered.wait(5)
        cancellation.start()
        assert attempted.wait(5)
        assert not cancelled.wait(0.05)
    finally:
        release.set()
        worker.join(5)
        if cancellation.ident is not None:
            cancellation.join(5)
    assert not worker.is_alive() and not cancellation.is_alive()
    if failure:
        assert observed == {"error": "denied", "cancel": "requested"}
        assert not context.committed
    else:
        assert observed == {"durable": True, "result": "saved", "cancel": "committed"}
        assert context.committed


def test_commit_action_preserves_pre_cancel_and_contextless_behavior():
    commit_action = getattr(context_module, "commit_action", None)
    assert callable(commit_action)
    calls = []
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        commit_action(lambda: calls.append("should not run"))
    assert calls == []
    assert commit_action(lambda: "no context") == "no context"


def test_blocked_autosave_does_not_hold_query_lane_or_session_lock(storage, monkeypatch):
    tree, sessions, snapshot = storage
    tree.list()
    entered, release = threading.Event(), threading.Event()
    original_commit = tree._commit

    def slow_commit(connection):
        entered.set()
        assert release.wait(5)
        original_commit(connection)

    monkeypatch.setattr(tree, "_commit", slow_commit)

    def dispatch(method, parameters):
        if method == "save_search_node":
            return tree.save(str(uuid.uuid4()), snapshot.token, None, sessions)
        assert method == "search"
        current = sessions.put([(9, None)], {}, {}, {})
        return {"sessionId": current.token}

    output = OutputPipe()
    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    try:
        scheduler.submit("save", "save_search_node", {}, 10)
        assert entered.wait(5)
        scheduler.submit("next-query", "search", {}, 10)
        response = output.receive(timeout=1)
        assert response["id"] == "next-query" and "result" in response
    finally:
        release.set()
        scheduler.finish()


def test_preparing_array_does_not_hold_session_container_lock(monkeypatch):
    from sfx_model_kit import search_sessions

    sessions = SearchSessions()
    original = sessions.put([(1, None)], {}, {}, {})
    assert hasattr(sessions, "lock"), "Shared session ownership requires an explicit narrow lock"
    entered, release = threading.Event(), threading.Event()
    original_empty = search_sessions.np.empty

    def slow_empty(*arguments, **keywords):
        entered.set()
        assert release.wait(5)
        return original_empty(*arguments, **keywords)

    monkeypatch.setattr(search_sessions.np, "empty", slow_empty)
    worker = threading.Thread(target=lambda: sessions.prepare([(2, None)], {}, {}, {}))
    worker.start()
    try:
        assert entered.wait(5)
        assert sessions.lock.acquire(timeout=0.5)
        try:
            assert sessions.get(original.token) is original
        finally:
            sessions.lock.release()
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()

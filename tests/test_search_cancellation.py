import pytest
import threading

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_already_cancelled_search_does_not_access_service_state():
    from sfx_model_kit.desktop_service import DesktopService

    context = RequestContext()
    context.cancel()
    untouched = DesktopService.__new__(DesktopService)
    with request_context(context), pytest.raises(RequestCancelled):
        untouched.search("door", mode="semantic")


def test_model_verification_cancellation_skips_runtime_construction(monkeypatch, tmp_path):
    from sfx_model_kit import desktop_service

    context = RequestContext()
    instance = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    instance.runtime = None
    instance.model_hashes = None
    instance.model_verification_restart = None
    instance._model_lock = threading.RLock()
    instance.model_root = tmp_path

    def verified(root):
        context.cancel()
        return {}

    monkeypatch.setattr(desktop_service, "verify_models", verified)
    monkeypatch.setattr(desktop_service, "ClapRuntime", lambda *args, **kwargs: pytest.fail("Cancelled verification must not create model sessions"))
    with request_context(context), pytest.raises(RequestCancelled):
        instance.models()


def assert_no_publication(service):
    assert not service.search_sessions.snapshots
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM search_history").fetchone()[0] == 0


def test_cancel_after_text_model_skips_similarity_and_publication(service):
    context = RequestContext()
    original = service.runtime.embed_text

    def embed(text):
        result = original(text)
        context.cancel()
        return result

    service.runtime.embed_text = embed
    service._semantic = lambda *args: pytest.fail("Cancelled text model result must not enter similarity search")
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("door", mode="semantic")
    assert_no_publication(service)


def test_translation_cancellation_is_not_a_keyword_fallback_warning(service):
    def cancelled(text, *, prepare_text=False):
        assert prepare_text
        raise RequestCancelled()

    service.translate = cancelled
    with request_context(RequestContext()), pytest.raises(RequestCancelled):
        service.search("金属门", mode="hybrid")
    assert_no_publication(service)


def test_cancel_after_ranking_does_not_create_snapshot_or_history(service):
    context = RequestContext()
    original = service._semantic

    def similarity(*args):
        result = original(*args)
        context.cancel()
        return result

    service._semantic = similarity
    with request_context(context), pytest.raises(RequestCancelled):
        service.search("door", mode="semantic")
    assert_no_publication(service)


def test_cancel_during_committed_history_does_not_lie_about_rollback(service):
    context = RequestContext()
    original = service.organization.record_search
    outcomes = []

    def history(options):
        outcomes.append(context.cancel())
        return original(options)

    service.organization.record_search = history
    with request_context(context):
        result = service.search("metal", mode="keyword")
    assert outcomes == ["committed"]
    assert result["sessionId"] in service.search_sessions.snapshots
    assert result["historyReceipt"]["durable"] is True
    service.history.flush(timeout=3)
    with connect(service.database) as connection:
        assert connection.execute("SELECT query FROM search_history").fetchone()[0] == "metal"


def test_real_service_wire_cancels_before_model_publication_and_new_search_survives(service):
    import json
    import threading
    from test_worker_scheduling import RunningServer

    entered = threading.Event()
    release = threading.Event()
    original = service.runtime.embed_text

    def embed(text):
        if text == "old semantic":
            entered.set()
            assert release.wait(5)
        return original(text)

    service.runtime.embed_text = embed
    server = RunningServer(service)

    def scheduled(request_id, query, generation):
        server.input.frames.put((json.dumps({"version": 1, "id": request_id, "method": "search",
            "params": {"query": query, "mode": "semantic"}, "scheduling": {"scope": "search", "generation": generation}}) + "\n").encode())

    try:
        scheduled("old", "old semantic", 1)
        assert entered.wait(3)
        server.input.send("cancel", "cancel_request", {"scope": "search", "generation": 1})
        assert server.output.receive()["result"]["status"] == "requested"
        scheduled("new", "new semantic", 2)
        release.set()
        responses = {response["id"]: response for response in (server.output.receive(timeout=10), server.output.receive(timeout=10))}
        assert responses["old"]["error"]["code"] == "RequestCancelled"
        assert responses["new"]["result"]["query"] == "new semantic"
        assert len(service.search_sessions.snapshots) == 1
        service.history.flush(timeout=3)
        with connect(service.database) as connection:
            assert [row[0] for row in connection.execute("SELECT query FROM search_history")] == ["new semantic"]
    finally:
        release.set()
        server.close()

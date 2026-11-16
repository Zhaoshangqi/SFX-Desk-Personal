from concurrent.futures import ThreadPoolExecutor
import threading
import time

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_concurrent_translator_initialization_is_singleton(service, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    constructions = []

    class Translator:
        def __init__(self, root, *, verification_cache=None):
            constructions.append(root)
            entered.set()
            assert release.wait(3)

        def translate(self, query):
            return "sound"

    monkeypatch.setattr(desktop_service, "LocalTranslator", Translator)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(service.translate, "声音")
        assert entered.wait(3)
        second = executor.submit(service.translate, "声音")
        time.sleep(.05)
        release.set()
        assert first.result(timeout=3) == second.result(timeout=3)
    assert len(constructions) == 1


def test_completed_verification_is_reused_after_warmup_cancellation(service, monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
    import pytest

    context = RequestContext()
    calls = []
    runtime = service.runtime
    service.runtime = None
    service.model_hashes = None

    def verify(root):
        calls.append(root)
        context.cancel()
        return {"verified": "hash"}

    monkeypatch.setattr(desktop_service, "verify_models", verify)
    monkeypatch.setattr(desktop_service, "ClapRuntime", lambda *args, **kwargs: runtime)
    with request_context(context), pytest.raises(RequestCancelled):
        service.models()
    assert service.runtime is None
    assert service.models() is runtime
    assert len(calls) == 1


def test_completed_translator_is_reused_after_warmup_cancellation(service, monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
    import pytest

    context = RequestContext()
    constructions = []

    class Translator:
        def __init__(self, root, *, verification_cache=None):
            constructions.append(root)
            context.cancel()

        def translate(self, query):
            return "sound"

    monkeypatch.setattr(desktop_service, "LocalTranslator", Translator)
    with request_context(context), pytest.raises(RequestCancelled):
        service.translate("声音")
    assert service.translate("声音")["translated"] == "sound"
    assert len(constructions) == 1


def test_warmup_populates_resources_without_search_history_or_nodes(service, monkeypatch):
    class Translator:
        def __init__(self, root, *, verification_cache=None):
            pass

        def translate(self, query):
            return "sound"

    monkeypatch.setattr(desktop_service, "LocalTranslator", Translator)
    monkeypatch.setattr(service, "search", lambda **params: (_ for _ in ()).throw(AssertionError("No synthetic user search")))
    with connect(service.database) as connection:
        before = connection.execute("SELECT count(*) FROM user_search_history").fetchone()[0]
    service.start_search_warmup(delay_seconds=0)
    deadline = time.monotonic() + 5
    while service.search_warmup.status()["state"] not in ("ready", "partial", "cancelled") and time.monotonic() < deadline:
        time.sleep(.01)
    assert service.search_warmup.status()["state"] == "ready", service.search_warmup.status()
    assert service.translator is not None
    assert service.semantic_text_index.statistics["projectedRows"] > 0
    assert service.identity_cache.retained_rows > 0
    assert service.vector_cache.matrices
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM user_search_history").fetchone()[0] == before
    assert service.history.status(receipt_ids=[])["pending"] == 0


def test_foreground_ai_cancels_background_but_browse_does_not(service, monkeypatch):
    service.start_search_warmup(delay_seconds=60)
    monkeypatch.setattr(service, "search", lambda **params: params)
    service.dispatch("search", {"query": "", "mode": "keyword"})
    assert service.search_warmup.status()["state"] == "waiting"
    assert service.dispatch("search", {"query": "door", "mode": "hybrid"})["query"] == "door"
    deadline = time.monotonic() + 3
    while service.search_warmup.status()["state"] != "cancelled" and time.monotonic() < deadline:
        time.sleep(.01)
    assert service.search_warmup.status()["state"] == "cancelled"


def test_close_waits_for_admitted_warmup_before_closing_shared_caches(service):
    from sfx_model_kit.search_warmup import SearchWarmup

    entered = threading.Event()
    release = threading.Event()

    def delayed():
        entered.set()
        assert release.wait(5)

    service.search_warmup = SearchWarmup([("delayed", delayed)], delay_seconds=0)
    service.search_warmup.start()
    assert entered.wait(2)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(service.close)
        try:
            time.sleep(1.1)
            assert not service.semantic_text_index._closed
        finally:
            release.set()
            future.result(timeout=3)
    assert service.semantic_text_index._closed


def test_external_reference_search_reuses_inflight_warmup_verification(service, monkeypatch):
    from sfx_model_kit.search_warmup import SearchWarmup
    from test_external_reference import reference

    entered = threading.Event()
    release = threading.Event()
    foreground_at_guard = threading.Event()
    descriptor = reference()
    hashes = {desktop_service.AUDIO_MODEL_PATH: descriptor["modelSha256"]}
    verifications = []
    original_lock = service._model_lock

    class ObservedLock:
        def acquire(self, *args, **kwargs):
            if entered.is_set():
                foreground_at_guard.set()
            return original_lock.acquire(*args, **kwargs)

        def release(self):
            original_lock.release()

    def verify(root):
        verifications.append(root)
        if len(verifications) == 1:
            entered.set()
            assert release.wait(5)
        else:
            foreground_at_guard.set()
        return hashes

    service.runtime = None
    service.model_hashes = None
    monkeypatch.setattr(service, "_model_lock", ObservedLock())
    monkeypatch.setattr(desktop_service, "verify_models", verify)
    service.search_warmup = SearchWarmup([("models", service.models)], delay_seconds=0)
    service.search_warmup.start()
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            assert entered.wait(2)
            foreground = executor.submit(service.dispatch, "search", {"mode": "audio", "external_reference": descriptor})
            assert foreground_at_guard.wait(2)
            assert verifications == [service.model_root]
            assert service.search_warmup.status()["state"] == "cancelled"
            assert not foreground.done()
        finally:
            release.set()
        result = foreground.result(timeout=3)
    assert service.search_warmup.close()
    assert result["externalReference"]["fileName"] == descriptor["fileName"]
    assert verifications == [service.model_root]
    assert service.model_hashes is hashes
    assert service.runtime is None


def test_external_reference_can_cancel_while_waiting_for_model_lock(service, monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
    from test_external_reference import reference
    import pytest

    at_guard = threading.Event()
    verifications = []
    context = RequestContext()
    descriptor = reference()
    original_lock = service._model_lock

    class ObservedLock:
        def acquire(self, *args, **kwargs):
            at_guard.set()
            return original_lock.acquire(*args, **kwargs)

        def release(self):
            original_lock.release()

    def verify(root):
        verifications.append(root)
        at_guard.set()
        return {desktop_service.AUDIO_MODEL_PATH: descriptor["modelSha256"]}

    def search():
        with request_context(context):
            context.start()
            return service.search(mode="audio", external_reference=descriptor)

    service.model_hashes = None
    monkeypatch.setattr(service, "_model_lock", ObservedLock())
    monkeypatch.setattr(desktop_service, "verify_models", verify)
    with ThreadPoolExecutor(max_workers=1) as executor:
        original_lock.acquire()
        try:
            foreground = executor.submit(search)
            assert at_guard.wait(2)
            context.cancel()
            with pytest.raises(RequestCancelled):
                foreground.result(timeout=1)
            assert verifications == []
            assert service.model_hashes is None
        finally:
            original_lock.release()
            context.finish()


def test_external_reference_retains_completed_verification_before_cancel_checkpoint(service, monkeypatch):
    from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
    from test_external_reference import reference
    import pytest

    context = RequestContext()
    descriptor = reference()
    hashes = {desktop_service.AUDIO_MODEL_PATH: descriptor["modelSha256"]}
    calls = []

    def verify(root):
        calls.append(root)
        context.cancel()
        return hashes

    service.model_hashes = None
    monkeypatch.setattr(desktop_service, "verify_models", verify)
    with monkeypatch.context() as guarded:
        guarded.setattr(service, "_semantic", lambda *args, **kwargs: pytest.fail("Cancelled verification must stop before vector search"))
        with request_context(context), pytest.raises(RequestCancelled):
            service.search(mode="audio", external_reference=descriptor)
    assert service.model_hashes is hashes
    assert service.search(mode="audio", external_reference=descriptor)["externalReference"]["fileName"] == descriptor["fileName"]
    assert calls == [service.model_root]

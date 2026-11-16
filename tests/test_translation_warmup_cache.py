import threading
from concurrent.futures import ThreadPoolExecutor

from test_desktop_service import service
from test_desktop_store import fixture_store


def test_cached_translation_does_not_wait_for_model_initialization(service, monkeypatch):
    from sfx_model_kit import desktop_service

    monkeypatch.setattr(desktop_service, "translation_binding", lambda *args: ["test"])
    monkeypatch.setattr(desktop_service, "prepare_query_terms", lambda text: text)
    monkeypatch.setattr(service.translation_restart, "get", lambda binding: b"revolver")
    entered, release = threading.Event(), threading.Event()

    def initializing():
        with service._translation_lock:
            entered.set()
            release.wait(5)

    with ThreadPoolExecutor(max_workers=2) as executor:
        background = executor.submit(initializing)
        assert entered.wait(2)
        result = executor.submit(service.translate, "左轮")
        try:
            assert result.result(timeout=.5)["translated"] == "revolver"
        finally:
            release.set()
            background.result(timeout=2)

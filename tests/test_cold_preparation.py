import threading

from sfx_model_kit.cold_preparation import ColdPreparation
from sfx_model_kit import prepared_sessions
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_starts_once_and_close_joins():
    entered, release = threading.Event(), threading.Event()
    calls = []
    def load():
        calls.append(True)
        entered.set()
        assert release.wait(3)
    preparation = ColdPreparation(load)
    try:
        preparation.start()
        assert entered.wait(1)
        preparation.start()
        assert calls == [True]
    finally:
        release.set()
        preparation.close()
    assert not preparation.alive
    preparation.start()
    assert calls == [True]


def test_chinese_search_prepares_text_while_translating(service, monkeypatch):
    from sfx_model_kit import desktop_service
    monkeypatch.setenv('SFX_NATIVE_CPU_SESSION', '1')
    monkeypatch.setattr(prepared_sessions, 'native_enabled', lambda: True)
    entered, release = threading.Event(), threading.Event()
    def prepare():
        entered.set()
        assert release.wait(3)
    service.runtime.prepare_text = prepare
    monkeypatch.setattr(desktop_service, 'translation_binding', lambda *args: None)
    monkeypatch.setattr(desktop_service, 'prepare_query_terms', lambda text: text)
    class Translator:
        def __init__(self, *args, **kwargs):
            assert entered.wait(1)
            release.set()
        def translate(self, text):
            return 'door'
    monkeypatch.setattr(desktop_service, 'LocalTranslator', Translator)
    try:
        result = service.search('声音')
        assert result['results']
        assert release.is_set()
    finally:
        release.set()


def test_cached_translation_does_not_force_text_session(service, monkeypatch):
    from sfx_model_kit import desktop_service
    monkeypatch.setenv('SFX_NATIVE_CPU_SESSION', '1')
    monkeypatch.setattr(prepared_sessions, 'native_enabled', lambda: True)
    calls = []
    service.runtime.prepare_text = lambda: calls.append(True)
    monkeypatch.setattr(desktop_service, 'translation_binding', lambda *args: ['fixture'])
    monkeypatch.setattr(service.translation_restart, 'get', lambda binding: b'door')
    service.search('声音')
    service.search('声音', mode='keyword')
    service.text_preparation.close()
    assert not calls


def test_uncached_translation_overlaps_vector_preparation(service, monkeypatch):
    from sfx_model_kit import desktop_service
    monkeypatch.setenv('SFX_NATIVE_CPU_SESSION', '1')
    monkeypatch.setattr(prepared_sessions, 'native_enabled', lambda: True)
    entered, release = threading.Event(), threading.Event()
    def prepare():
        entered.set()
        assert release.wait(3)
    service.vector_preparation._load = prepare
    monkeypatch.setattr(desktop_service, 'translation_binding', lambda *args: None)
    monkeypatch.setattr(desktop_service, 'prepare_query_terms', lambda text: text)
    class Translator:
        def __init__(self, *args, **kwargs):
            assert entered.wait(1)
            release.set()
        def translate(self, text):
            return 'door'
    monkeypatch.setattr(desktop_service, 'LocalTranslator', Translator)
    try:
        assert service.search('声音')['results']
    finally:
        release.set()
        service.close()
    assert not service.vector_preparation.alive

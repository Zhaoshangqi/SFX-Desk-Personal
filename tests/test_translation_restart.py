import json

from test_desktop_service import service
from test_desktop_store import fixture_store
from sfx_model_kit import desktop_service


def test_translation_reopens_without_loading_model_and_invalidates(service, monkeypatch):
    folder = service.model_root / 'translation'
    folder.mkdir(parents=True)
    manifest = folder / 'manifest.json'
    manifest.write_text(json.dumps({'files': {}}))
    calls = []

    class Translator:
        def __init__(self, root, verification_cache=None):
            calls.append('loaded')

        def translate(self, text):
            return 'test sound'

    monkeypatch.setattr(desktop_service, 'LocalTranslator', Translator)
    first = service.translate('一种奇怪的响动')
    service.translator = None
    assert service.translate('一种奇怪的响动') == first
    assert calls == ['loaded']
    manifest.write_text(json.dumps({'files': {}, 'revision': 2}))
    service.translator = None
    assert service.translate('一种奇怪的响动') == first
    assert calls == ['loaded', 'loaded']
    service.translator = None
    service._warm_translation()
    assert service.translator is not None
    assert calls == ['loaded', 'loaded', 'loaded']

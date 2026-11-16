from types import SimpleNamespace
from threading import RLock

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.translation import translate_search_text


@pytest.fixture
def service(tmp_path):
    instance = object.__new__(DesktopService)
    instance.model_root = tmp_path / "no-models"
    instance.translator = None
    instance._translation_lock = RLock()
    return instance


@pytest.mark.parametrize("query,expected", [
    ("弓箭", "bow and arrow shoot"),
    ("光剑", "lightsaber"),
    ("跳弹", "bullet ricochet"),
    ("噼里啪啦", "crackling firecracker popping sizzle"),
    ("日本太鼓", "taiko"),
    ("手碟琴", "handpan"),
    ("半兽人", "orc creature growl"),
    ("弓箭、弓箭", "bow and arrow shoot、bow and arrow shoot"),
    ("Sci-Fi 弓箭!", "Sci-Fi bow and arrow shoot!"),
])
def test_domain_terms_are_prepared_without_loading_translation_model(service, monkeypatch, query, expected):
    def forbidden_model(*args):
        pytest.fail("Fully prepared sound terms must bypass Marian")

    monkeypatch.setattr("sfx_model_kit.desktop_service.LocalTranslator", forbidden_model)
    result = service.translate(query)
    assert result == {"original": query, "translated": expected, "model": "native-sfx-terms-v1"}
    assert service.translator is None


def test_only_remaining_chinese_runs_enter_translation_after_domain_preparation(service):
    calls = []

    def translate(text):
        calls.append(text)
        return {"科幻": "Science fiction.", "发射": "Fire."}[text]

    service.translator = SimpleNamespace(translate=translate)
    result = service.translate("FPS 科幻弓箭发射")
    assert result["translated"] == "FPS Science fiction bow and arrow shoot Fire"
    assert calls == ["科幻", "发射"]
    assert result["model"] == "local-marian-native-terms-beam4-runs-v4"


@pytest.mark.parametrize("query", ["Archers", "bow and arrow shoot", "The spiders fire.", "  FPS ARMOR!  "])
def test_literal_english_is_not_rewritten_or_translated(service, query):
    assert service.translate(query) == {"original": query, "translated": query, "model": None}
    assert service.translator is None


@pytest.mark.parametrize("query,translated", [
    ("蛛丝发射", "The spiders are firing"),
    ("FPS游戏中主角修甲时铁板与衣服接触摩擦声", "friction between armor and clothing"),
])
def test_unmapped_controls_keep_existing_run_translation(service, query, translated):
    calls = []
    service.translator = SimpleNamespace(translate=lambda text: calls.append(text) or translated + ".")
    assert service.translate(query)["translated"] == ("FPS " if query.startswith("FPS") else "") + translated
    assert calls == [query.removeprefix("FPS")]


def test_long_domain_input_is_rejected_before_model_initialization(service, monkeypatch):
    monkeypatch.setattr("sfx_model_kit.desktop_service.LocalTranslator",
                        lambda *args: pytest.fail("Input bound must precede model initialization"))
    with pytest.raises(ValueError, match="过长"):
        service.translate("弓箭" * 1025)


def test_generated_sentence_cleaning_still_preserves_literal_english():
    translator = SimpleNamespace(translate=lambda text: "Sound.")
    assert translate_search_text("SFX中文!", translator) == "SFX Sound !"


def test_ordered_terms_cover_all_entries_and_repeat_preparation_is_idempotent():
    from sfx_model_kit.query_terms import prepare_query_terms, sound_query_terms

    terms = sound_query_terms()
    assert len(terms) == 211
    for source, target in terms:
        assert prepare_query_terms(source) == target
        assert prepare_query_terms(prepare_query_terms(source)) == target
    assert prepare_query_terms("日本太鼓 太鼓") == "taiko taiko"
    assert prepare_query_terms("噼里啪啦噼啪") == "crackling firecracker popping sizzlecrackle pop snapping sizzle"

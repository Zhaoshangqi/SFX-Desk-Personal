from types import SimpleNamespace

import pytest

from test_desktop_service import service
from test_desktop_store import fixture_store
from test_translation import tokenizer_only_translator


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
@pytest.mark.parametrize("policy", [None, {"version": 1, "mode": "auto"}])
def test_unknown_translation_does_not_search_eos_or_return_the_catalog(service, mode, policy):
    translator = tokenizer_only_translator()

    def forbidden(*args, **kwargs):
        pytest.fail("Rejected translation must not run either model")

    translator.encoder = SimpleNamespace(run=forbidden)
    service.translator = translator
    service.runtime.embed_text = forbidden
    result = service.search("铠甲", mode=mode, retrieval_policy=policy)
    assert "词表" in result["warning"]
    assert result["translatedQuery"] is None
    assert result["results"] == []
    assert result["total"] == 0


def test_keyword_search_never_invokes_translation_guard(service):
    def forbidden(*args, **kwargs):
        pytest.fail("Keyword mode must not translate or embed")

    service.translate = forbidden
    service.runtime.embed_text = forbidden
    result = service.search("metal", mode="keyword")
    assert result["results"]
    assert not result["warning"]


def test_mixed_search_translates_chinese_run_without_sending_fps_to_marian(service):
    inputs = []

    def translate(text):
        inputs.append(text)
        return "translated run"

    service.translator = SimpleNamespace(translate=translate)
    literal = "FPS游戏中主角修甲时铁板与衣服接触摩擦声"
    result = service.translate(literal)
    assert inputs == ["游戏中主角修甲时铁板与衣服接触摩擦声"]
    assert result["original"] == literal
    assert result["translated"] == "FPS translated run"
    inputs.clear()
    assert service.translate("蛛丝发射")["translated"] == "translated run"
    assert inputs == ["蛛丝发射"]


def test_generated_translation_trims_native_trailing_punctuation_only(service):
    service.translator = SimpleNamespace(translate=lambda text: "  The spiders are firing.,，。  ")
    assert service.translate("蛛丝发射")["translated"] == "The spiders are firing"
    assert service.translate("The spiders fire.")["translated"] == "The spiders fire."


def test_mixed_cleanup_preserves_english_suffix_and_cleans_each_generated_run(service):
    service.translator = SimpleNamespace(translate=lambda text: "Armor.")
    assert service.translate("铠甲 FPS.")["translated"] == "Armor FPS."


def test_generated_suffix_stripping_stops_at_intervening_space(service):
    service.translator = SimpleNamespace(translate=lambda text: "Armor. ,")
    assert service.translate("铠甲")["translated"] == "Armor."

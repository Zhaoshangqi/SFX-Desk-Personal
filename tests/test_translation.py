import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from tokenizers import Tokenizer, models, pre_tokenizers

from sfx_model_kit.translation import LocalTranslator, beam_decode, contains_chinese, load_source_vocabulary


def tokenizer_only_translator(unknown_id=0):
    source = Tokenizer(models.Unigram([
        ("</s>", 0.0), ("<s>", 0.0), ("▁", -1.0), ("甲", -1.0), ("门", -1.0),
    ], unk_id=unknown_id))
    source.pre_tokenizer = pre_tokenizers.Metaspace()
    translator = object.__new__(LocalTranslator)
    translator.source = source
    translator.source_unknown_id = unknown_id
    translator.source_vocabulary = None
    translator.manifest = {"eosId": 0, "maxSourceTokens": 256, "startId": 5, "padId": 5,
                           "beamSize": 4, "maxTargetTokens": 96}
    translator.forbidden_ids = np.asarray([1, 5])
    return translator


@pytest.mark.parametrize("query", ["铠甲", "门铠", "铠", "龘甲"])
@pytest.mark.parametrize("unknown_id", [0, 1])
def test_unknown_source_piece_is_rejected_before_model_inference(query, unknown_id):
    translator = tokenizer_only_translator(unknown_id)

    def forbidden_inference(*args, **kwargs):
        pytest.fail("An unknown source piece aliased to EOS must not reach the encoder")

    translator.encoder = SimpleNamespace(run=forbidden_inference)
    assert translator.source_unknown_id in translator.source.encode(query).ids
    with pytest.raises(ValueError, match="词表"):
        translator.translate(query)


def test_known_source_ids_and_single_appended_eos_stay_unchanged(monkeypatch):
    translator = tokenizer_only_translator()
    captured = []

    def encoder_run(outputs, inputs):
        captured.append(inputs["input_ids"].tolist()[0])
        return [np.zeros((1, 2, 3))]

    translator.encoder = SimpleNamespace(run=encoder_run)
    translator.target = SimpleNamespace(decode=lambda *args, **kwargs: "metal door")
    monkeypatch.setattr("sfx_model_kit.translation.native_beam_decode", lambda *args, **kwargs: [3])
    assert translator.translate("甲门") == "metal door"
    assert captured == [translator.source.encode("甲门").ids + [0]]
    assert translator.translate("  metal door  ") == "metal door"
    assert len(captured) == 1


def test_local_translator_uses_native_finished_beam_policy(monkeypatch):
    translator = tokenizer_only_translator()
    translator.encoder = SimpleNamespace(run=lambda *args: [np.zeros((1, 2, 3))])
    translator.target = SimpleNamespace(decode=lambda ids, **kwargs: "native output" if ids == [3] else "old early stop")
    monkeypatch.setattr("sfx_model_kit.translation.beam_decode", lambda *args, **kwargs: [2])
    monkeypatch.setattr("sfx_model_kit.translation.native_beam_decode", lambda *args, **kwargs: [3], raising=False)
    assert translator.translate("甲门") == "native output"


@pytest.mark.parametrize("query", ["铠甲", "门铠", "铠"])
def test_canonical_vocabulary_recovers_real_piece_instead_of_eos(query, monkeypatch):
    translator = tokenizer_only_translator()
    translator.source_vocabulary = {"▁": 2, "甲": 3, "门": 4, "铠": 6}
    captured = []
    translator.encoder = SimpleNamespace(run=lambda outputs, inputs: captured.append(inputs["input_ids"][0].tolist()) or [np.zeros((1, 2, 3))])
    translator.target = SimpleNamespace(decode=lambda *args, **kwargs: "Armor.")
    monkeypatch.setattr("sfx_model_kit.translation.native_beam_decode", lambda *args, **kwargs: [3])
    assert translator.translate(query) == "Armor."
    assert captured == [[translator.source_vocabulary[piece] for piece in translator.source.encode(query).tokens] + [0]]


def test_canonical_vocabulary_rejects_unmapped_piece_even_if_conversion_has_an_id():
    translator = tokenizer_only_translator()
    translator.source_vocabulary = {"▁": 2, "门": 4}
    translator.encoder = SimpleNamespace(run=lambda *args, **kwargs: pytest.fail("Missing canonical piece must not enter inference"))
    with pytest.raises(ValueError, match="词表"):
        translator.translate("甲")


def test_canonical_unknown_uses_real_unknown_embedding_not_eos(monkeypatch):
    translator = tokenizer_only_translator()
    translator.source_vocabulary = {"<unk>": 1, "▁": 2, "甲": 3, "门": 4, "铠": 6}
    captured = []
    translator.encoder = SimpleNamespace(run=lambda outputs, inputs: captured.append(inputs["input_ids"][0].tolist()) or [np.zeros((1, 2, 3))])
    translator.target = SimpleNamespace(decode=lambda *args, **kwargs: "a sound")
    monkeypatch.setattr("sfx_model_kit.translation.native_beam_decode", lambda *args, **kwargs: [3])
    assert translator.translate("龘甲") == "a sound"
    assert captured == [[2, 1, 3, 0]]


def vocabulary_fixture(tmp_path, vocabulary=None):
    from sfx_model_kit.desktop_store import digest

    values = vocabulary if vocabulary is not None else {"</s>": 0, "<unk>": 1, "▁": 2, "甲": 3, "门": 4, "<pad>": 5, "铠": 6}
    path = tmp_path / "source-vocab.json"
    path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    manifest = {"files": {path.name: digest(path)}, "vocabSize": 7, "eosId": 0, "padId": 5}
    configuration = json.loads(tokenizer_only_translator().source.to_str())
    return manifest, configuration, values


def test_canonical_vocabulary_requires_declared_hash_and_matching_source_ids(tmp_path):
    manifest, configuration, values = vocabulary_fixture(tmp_path)
    assert load_source_vocabulary(tmp_path, manifest, configuration) == values
    assert load_source_vocabulary(tmp_path, {**manifest, "files": {}}, configuration) is None
    (tmp_path / "source-vocab.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        load_source_vocabulary(tmp_path, manifest, configuration)


@pytest.mark.parametrize("kind", ["duplicate", "boolean", "outside", "missing", "eos", "unknown", "conflict", "not_object"])
def test_invalid_canonical_vocabulary_fails_closed(tmp_path, kind):
    values = {"</s>": 0, "<unk>": 1, "▁": 2, "甲": 3, "门": 4, "<pad>": 5, "铠": 6}
    if kind == "duplicate":
        values["铠"] = 3
    elif kind == "boolean":
        values["<unk>"] = True
    elif kind == "outside":
        values["铠"] = 7
    elif kind == "missing":
        values.pop("铠")
    elif kind == "eos":
        values["</s>"], values["铠"] = 6, 0
    elif kind == "unknown":
        values["replacement"] = values.pop("<unk>")
    elif kind == "conflict":
        values["甲"], values["铠"] = 6, 3
    else:
        values = list(values)
    manifest, configuration, _ = vocabulary_fixture(tmp_path, values)
    with pytest.raises(ValueError, match="[Cc]anonical"):
        load_source_vocabulary(tmp_path, manifest, configuration)


def test_beam_search_masks_padding_placeholders_and_keeps_finished_hypotheses():
    def decoder(ids, hidden):
        logits = np.full((len(ids), 6), -20., dtype=np.float32)
        logits[:, 5] = 100
        logits[:, 4] = 90
        if ids.shape[1] == 1:
            logits[:, 1] = 8
            logits[:, 2] = 7
        else:
            logits[:, 0] = 10
        return logits
    result = beam_decode(decoder, np.zeros((1, 2, 3)), 5, 0, 5, beams=2, max_tokens=4, forbidden_ids=[4])
    assert result == [1]


def test_no_finished_translation_is_not_returned_as_success():
    def decoder(ids, hidden):
        logits = np.zeros((len(ids), 4))
        logits[:, 1] = 100
        logits[:, 0] = -1000
        return logits
    with pytest.raises(ValueError, match="长度"):
        beam_decode(decoder, np.zeros((1, 1, 2)), 3, 0, 3, beams=1, max_tokens=1)


def test_translation_missing_model_is_explicit(tmp_path):
    with pytest.raises(FileNotFoundError, match="翻译组件"):
        LocalTranslator(tmp_path)
    assert contains_chinese("金属 door")
    assert not contains_chinese("metal door")


def test_real_local_translation_and_cached_repeat(monkeypatch):
    model_root = Path(__file__).parents[1] / "models"
    if not (model_root / "translation/manifest.json").is_file():
        pytest.skip("Local translation artifacts are not installed")
    import onnxruntime as ort

    original_session = ort.InferenceSession

    def single_thread_session(path, options, **kwargs):
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return original_session(path, options, **kwargs)

    monkeypatch.setattr("sfx_model_kit.translation.ort.InferenceSession", single_thread_session)
    translator = LocalTranslator(model_root)
    assert translator.source_unknown_id == 0
    if translator.source_vocabulary is not None:
        assert translator.translate("铠甲") == "Armor."
    else:
        with pytest.raises(ValueError, match="词表"):
            translator.translate("龘甲")
    result = translator.translate("一个沉重的金属门猛地关上")
    assert "metal" in result.lower() and "door" in result.lower()
    assert "<NIL>" not in result and not contains_chinese(result)
    assert translator.translate("一个沉重的金属门猛地关上") == result
    assert translator.translate.cache_info().hits >= 1
    assert translator.translate("metal door") == "metal door"

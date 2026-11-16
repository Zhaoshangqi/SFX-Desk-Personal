import hashlib
import json
import os
from pathlib import Path
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / ".cache/official-translation-reference-20260909"
for name in ("HF_HOME", "TORCH_HOME"):
    os.environ[name] = str(REFERENCE / "runtime-cache")
for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY"):
    os.environ[name] = "1"
for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
import torch
import transformers
from safetensors.torch import load_file
from tokenizers import Tokenizer
from transformers import GenerationConfig, MarianConfig, MarianMTModel, MarianTokenizer

sys.path.append(str(ROOT / ".venv/Lib/site-packages"))
import onnxruntime as ort


QUERIES = ("蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "铠甲", "一个沉重的金属门猛地关上", "你好")


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main():
    output = ROOT / ".cache" / ("official-translation-parity-" + uuid.uuid4().hex)
    output.mkdir()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    manifest = json.loads((ROOT / "models/translation/manifest.json").read_text(encoding="utf-8"))
    weights_path = ROOT / ".cache/translation-contract-8d60d9e4e82d/pinned-marian/model.safetensors"
    assert digest(weights_path) == manifest["sourceWeightsSha256"]
    config = MarianConfig.from_pretrained(REFERENCE, local_files_only=True)
    config._attn_implementation = "eager"
    model = MarianMTModel(config).eval()
    weights = load_file(weights_path)
    loaded = model.load_state_dict(weights, strict=False)
    allowed_missing = {"model.encoder.embed_tokens.weight", "model.decoder.embed_tokens.weight", "lm_head.weight"}
    assert not loaded.unexpected_keys and set(loaded.missing_keys) <= allowed_missing, loaded
    shared = model.model.shared.weight
    assert all(shared.data_ptr() == alias.data_ptr() for alias in (model.model.encoder.embed_tokens.weight, model.model.decoder.embed_tokens.weight, model.lm_head.weight))
    assert torch.equal(shared, weights["model.shared.weight"].float())
    model.generation_config = GenerationConfig.from_pretrained(REFERENCE, local_files_only=True)
    reference_tokenizer = MarianTokenizer.from_pretrained(REFERENCE, local_files_only=True, clean_up_tokenization_spaces=True)
    supplied = Tokenizer.from_file(str(ROOT / "models/translation/tokenizer-source.json"))
    target = Tokenizer.from_file(str(ROOT / "models/translation/tokenizer-target.json"))
    vocabulary = json.loads((ROOT / "models/translation/tokenizer-target.json").read_text(encoding="utf-8"))["model"]["vocab"]
    forbidden = [index for index, (piece, _) in enumerate(vocabulary) if piece in ("<NIL>", "<s>")]
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    sessions = {name: ort.InferenceSession(str(ROOT / "models/translation" / (name + ".onnx")), options, providers=["CPUExecutionProvider"]) for name in ("encoder", "decoder")}
    report = {"transformersVersion": transformers.__version__, "torchVersion": torch.__version__, "weightHash": digest(weights_path),
              "missingTiedAliases": loaded.missing_keys, "generationDefaults": model.generation_config.to_dict(), "cases": []}
    prior = json.loads((ROOT / ".cache/translation-contract-8d60d9e4e82d/decoding-audit-corrected.json").read_text(encoding="utf-8"))
    old_outputs = {case["queryLiteral"]: case["custom"] for case in prior["cases"] if "custom" in case}
    with torch.inference_mode():
        for query in QUERIES:
            started = time.perf_counter()
            supplied_ids = supplied.encode(query).ids + [manifest["eosId"]]
            reference_ids = reference_tokenizer.encode(query)
            input_ids = torch.tensor([supplied_ids], dtype=torch.int64)
            expected_hidden = model.get_encoder()(input_ids=input_ids, attention_mask=torch.ones_like(input_ids)).last_hidden_state
            actual_hidden = sessions["encoder"].run(None, {"input_ids": input_ids.numpy()})[0]
            prefixes = [[manifest["startId"]], [manifest["startId"], *old_outputs[query]["ids"][:8]]]
            errors = []
            for prefix in prefixes:
                decoder_ids = torch.tensor([prefix], dtype=torch.int64)
                expected = model(input_ids=None, encoder_outputs=(expected_hidden,), attention_mask=torch.ones_like(input_ids), decoder_input_ids=decoder_ids, use_cache=False).logits[:, -1].numpy()
                actual = sessions["decoder"].run(None, {"decoder_ids": decoder_ids.numpy(), "encoder_hidden": actual_hidden})[0]
                errors.append({"prefixIds": prefix, "maxLogitError": float(np.max(np.abs(expected - actual))), "argmaxEqual": int(expected.argmax()) == int(actual.argmax())})
                np.testing.assert_allclose(actual, expected, rtol=.003, atol=.003)
            np.testing.assert_allclose(actual_hidden, expected_hidden.numpy(), rtol=.003, atol=.003)
            case = {"query": query, "suppliedIds": supplied_ids, "referenceIds": reference_ids,
                    "sameTokens": supplied_ids == reference_ids, "maxHiddenError": float(np.max(np.abs(actual_hidden - expected_hidden.numpy()))),
                    "decoderParity": errors, "legacyTranslationBeforeCanonicalVocabulary": old_outputs[query]["text"], "generations": []}
            for name, source_ids, beams, early, placeholders in (
                ("supplied-beam4-early-current-mask", supplied_ids, 4, True, True),
                ("reference-beam4-early-current-mask", reference_ids, 4, True, True),
                ("reference-beam6-hf-default-stopping", reference_ids, 6, False, False),
            ):
                inputs = torch.tensor([source_ids], dtype=torch.int64)
                generated = model.generate(input_ids=inputs, attention_mask=torch.ones_like(inputs), num_beams=beams, early_stopping=early,
                                           max_new_tokens=96, forced_eos_token_id=None, do_sample=False, renormalize_logits=True,
                                           bad_words_ids=[[manifest["padId"]], *([[token] for token in forbidden] if placeholders else [])])
                ids = generated[0].tolist()
                case["generations"].append({"variant": name, "ids": ids, "endedWithEos": ids[-1] == manifest["eosId"],
                                             "hfText": reference_tokenizer.decode(ids, skip_special_tokens=True), "suppliedTargetText": target.decode(ids[1:-1] if ids[-1] == manifest["eosId"] else ids[1:], skip_special_tokens=True)})
            case["seconds"] = time.perf_counter() - started
            report["cases"].append(case)
            print(json.dumps(case, ensure_ascii=False), flush=True)
    report["weightsUnchanged"] = digest(weights_path) == report["weightHash"]
    assert report["weightsUnchanged"]
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT=" + str(output / "report.json"), flush=True)


if __name__ == "__main__":
    main()

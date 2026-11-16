"""Offline bounded translation audit; hypothetical decoding policies are not native parity."""

import sys

sys.dont_write_bytecode = True

import argparse
from collections import defaultdict
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import patch

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np
import onnxruntime as ort

from quality_source_snapshot import plain_path
from sfx_model_kit.translation import LocalTranslator, beam_decode, contains_chinese


QUERIES = (
    "蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "铠甲",
    "一个沉重的金属门猛地关上", "你好", "metal door",
)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def known_piece_viterbi(tokenizer, vocabulary, text):
    grouped = defaultdict(list)
    for token_id, (piece, score) in enumerate(vocabulary):
        if piece and piece not in ("<NIL>", "<s>", "</s>"):
            grouped[piece[0]].append((piece, score, token_id))
    result = []
    normalized = tokenizer.normalizer.normalize_str(text)
    for chunk, _ in tokenizer.pre_tokenizer.pre_tokenize_str(normalized):
        best = [None] * (len(chunk) + 1)
        best[0] = (0.0, [])
        for position in range(len(chunk)):
            if best[position] is None:
                continue
            for piece, score, token_id in grouped[chunk[position]]:
                if chunk.startswith(piece, position):
                    end = position + len(piece)
                    candidate = (best[position][0] + score, [*best[position][1], token_id])
                    if best[end] is None or candidate[0] > best[end][0]:
                        best[end] = candidate
        if best[-1] is None:
            return None
        result.extend(best[-1][1])
    return result


def logprob_masked_beam(decoder, hidden, start_id, eos_id, forbidden, beams, max_tokens, stop_when_full):
    active = [((start_id,), 0.0)]
    completed = []
    for step in range(max_tokens):
        sequences = np.asarray([entry[0] for entry in active], dtype=np.int64)
        logits = decoder(sequences, np.repeat(hidden, len(active), axis=0)).astype(np.float64)
        logits -= logits.max(axis=1, keepdims=True)
        logprobs = logits - np.log(np.exp(logits).sum(axis=1, keepdims=True))
        logprobs[:, forbidden] = -np.inf
        if step == 0:
            logprobs[:, eos_id] = -np.inf
        scores = logprobs + np.asarray([entry[1] for entry in active])[:, None]
        flat = scores.ravel()
        chosen = np.argpartition(-flat, min(2 * beams, flat.size) - 1)[:2 * beams]
        chosen = sorted(chosen.tolist(), key=lambda position: (-flat[position], position))
        next_active = []
        for rank, position in enumerate(chosen):
            parent, token = divmod(position, scores.shape[1])
            if not np.isfinite(flat[position]):
                continue
            if token == eos_id:
                if rank < beams:
                    completed.append((float(flat[position]) / (step + 1), list(active[parent][0][1:])))
            elif len(next_active) < beams:
                next_active.append(((*active[parent][0], token), float(flat[position])))
        completed.sort(key=lambda entry: -entry[0])
        completed = completed[:beams]
        active = next_active
        if not active:
            break
        if len(completed) >= beams:
            if stop_when_full or completed[-1][0] >= max(entry[1] for entry in active) / max_tokens:
                break
    if not completed:
        raise ValueError("No completed hypothesis in diagnostic bound")
    return {"ids": completed[0][1], "normalizedLogScore": completed[0][0], "steps": step + 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-root", type=Path, required=True)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    root = plain_path(arguments.qa_root)
    if root.drive.lower() != "e:" or not root.is_relative_to(project / ".cache"):
        raise PermissionError("QA must be inside the E project cache")
    output = root / "decoding-audit.json"
    if output.exists():
        raise FileExistsError(output)
    for name in ("HF_HOME", "TORCH_HOME", "TEMP", "TMP"):
        os.environ[name] = str(root)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    original_session = ort.InferenceSession

    def single_thread_session(path, options, **kwargs):
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return original_session(path, options, **kwargs)

    with patch("sfx_model_kit.translation.ort.InferenceSession", side_effect=single_thread_session):
        translator = LocalTranslator(project / "models")
    source_document = json.loads((project / "models/translation/tokenizer-source.json").read_text(encoding="utf-8"))
    reference_files = {name: digest(root / "pinned-marian" / name) for name in
                       ("model.safetensors", "tokenizer-source.json", "tokenizer-target.json")}
    assert reference_files["model.safetensors"] == translator.manifest["sourceWeightsSha256"]
    for name in ("tokenizer-source.json", "tokenizer-target.json"):
        assert reference_files[name] == translator.manifest["files"][name]
    report = {
        "sourceFileSha256": reference_files, "manifest": translator.manifest,
        "translationPySha256": digest(project / "src/sfx_model_kit/translation.py"),
        "exporterSha256": digest(project / "scripts/export_translation.py"),
        "referenceAvailability": {name: importlib.util.find_spec(name) is not None for name in ("transformers", "sentencepiece")},
        "limits": ["No installed HF/SentencePiece or raw model config/SP model found in checked known locations.",
                   "Known-piece Viterbi shares the supplied normalizer/metaspace; it is not raw SentencePiece parity.",
                   "Logprob masking and finite-horizon stopping are explicit alternate algorithms, not recovered native or verified HF configuration.",
                   "Fixed ONNX weights and input IDs for decoding variants; no source/model writes or CLAP tests."],
        "sourceUnkId": source_document["model"]["unk_id"],
        "sourceUnkIdToken": translator.source.id_to_token(source_document["model"]["unk_id"]),
        "cases": [],
    }
    for query in QUERIES:
        encoding = translator.source.encode(query)
        tokens = list(encoding.ids)
        reference_tokens = known_piece_viterbi(translator.source, source_document["model"]["vocab"], query)
        case = {"queryLiteral": query, "sourceIdsBeforeEos": tokens.copy(), "sourcePieces": encoding.tokens,
                "unknownOffsets": [list(offset) for token_id, offset in zip(tokens, encoding.offsets) if token_id == source_document["model"]["unk_id"]],
                "knownPieceReferenceIds": reference_tokens, "knownPieceReferenceMatches": reference_tokens == tokens}
        if not contains_chinese(query):
            case["passthrough"] = translator.translate(query)
        else:
            eos = translator.manifest["eosId"]
            if not tokens or tokens[-1] != eos:
                tokens.append(eos)
            case["actualSourceIds"] = tokens
            hidden = translator.encoder.run(None, {"input_ids": np.asarray([tokens], dtype=np.int64)})[0]
            cached_logits = {}

            def decoder(ids, memory):
                key = (ids.shape, ids.tobytes())
                if key not in cached_logits:
                    cached_logits[key] = translator.decoder.run(None, {"decoder_ids": ids, "encoder_hidden": memory})[0]
                return cached_logits[key].copy()

            ids = beam_decode(decoder, hidden, translator.manifest["startId"], eos, translator.manifest["padId"],
                              translator.manifest["beamSize"], translator.manifest["maxTargetTokens"], translator.forbidden_ids)
            case["custom"] = {"ids": ids, "text": translator.target.decode(ids, skip_special_tokens=True).strip()}
            for early_stop in (True, False):
                alternative = logprob_masked_beam(
                    decoder, hidden, translator.manifest["startId"], eos,
                    np.unique([translator.manifest["padId"], *translator.forbidden_ids]),
                    translator.manifest["beamSize"], translator.manifest["maxTargetTokens"], early_stop)
                alternative["text"] = translator.target.decode(alternative["ids"], skip_special_tokens=True).strip()
                case["logprobMaskEarly" if early_stop else "logprobMaskBounded"] = alternative
            case["uniqueDecoderCalls"] = len(cached_logits)
        report["cases"].append(case)
        print(json.dumps(case), flush=True)
    report["pinnedSourcesUnchanged"] = reference_files == {name: digest(root / "pinned-marian" / name) for name in reference_files}
    with output.open("x", encoding="utf-8") as destination:
        json.dump(report, destination, ensure_ascii=False, indent=2)
    print("report=" + str(output), flush=True)


if __name__ == "__main__":
    main()

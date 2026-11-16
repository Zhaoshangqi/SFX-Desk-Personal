from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .desktop_store import digest
from .native_translation_beam import decode as native_beam_decode
from .request_context import checkpoint
from .model_restart import cached_digest
from .exact_math import exp_terms
from .prepared_sessions import cpu_session_pair


def contains_chinese(text: str) -> bool:
    return bool(re.search(r"[\u3400-\u9fff]", text))


def clean_translated_text(text):
    return re.sub(r"\s+", " ", text.strip().rstrip(",.，。").strip())


def translate_search_text(text, translator):
    if len(text) > 2048:
        raise ValueError("中文描述过长，请缩短后重试")
    chinese = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff]+)")
    runs = chinese.split(text)
    if not any(character.isalnum() for run in runs[::2] for character in run):
        return clean_translated_text(translator.translate(text))
    output = []
    for position, run in enumerate(runs):
        if position % 2:
            output.append(" " + clean_translated_text(translator.translate(run)) + " ")
        else:
            output.append(run)
    return re.sub(r"\s+", " ", "".join(output)).strip()


def beam_decode(decoder, encoder_hidden, start_id, eos_id, pad_id, beams=4, max_tokens=96, forbidden_ids=()):
    sequences = np.array([[start_id]], dtype=np.int64)
    scores = np.zeros(1, dtype=np.float64)
    finished = []
    for step in range(max_tokens):
        hidden = np.repeat(encoder_hidden, len(sequences), axis=0)
        logits = np.array(decoder(sequences, hidden), dtype=np.float64, copy=True)
        if logits.ndim != 2 or logits.shape[0] != len(sequences) or not np.isfinite(logits).all():
            raise ValueError("Invalid translation decoder logits")
        logits[:, pad_id] = -np.inf
        if len(forbidden_ids):
            logits[:, forbidden_ids] = -np.inf
        if step == 0:
            logits[:, eos_id] = -np.inf
        logits -= np.max(logits, axis=1, keepdims=True)
        probabilities = logits - np.log(np.exp(logits).sum(axis=1, keepdims=True))
        candidates = probabilities + scores[:, None]
        width = candidates.shape[1]
        flat = candidates.ravel()
        count = min(beams * 2, flat.size)
        best = np.argpartition(-flat, count - 1)[:count]
        best = sorted(best, key=lambda index: (-flat[index], int(index)))
        next_sequences, next_scores = [], []
        for rank, position in enumerate(best):
            parent, token = divmod(int(position), width)
            score = float(flat[position])
            if not np.isfinite(score):
                continue
            if token == eos_id:
                if rank < beams:
                    finished.append((score / (len(sequences[parent])), sequences[parent, 1:].tolist()))
            elif len(next_sequences) < beams:
                next_sequences.append([*sequences[parent], token])
                next_scores.append(score)
        if len(finished) >= beams or not next_sequences:
            break
        sequences = np.asarray(next_sequences, dtype=np.int64)
        scores = np.asarray(next_scores, dtype=np.float64)
    if not finished:
        raise ValueError("翻译未在长度限制内完成，请缩短声音描述")
    return max(finished, key=lambda result: result[0])[1]


def load_source_vocabulary(root, manifest, source_configuration, verification_cache=None):
    name = "source-vocab.json"
    if name not in manifest["files"]:
        return None
    if cached_digest(root / name, verification_cache, digest) != manifest["files"][name]:
        raise ValueError("Translation model checksum mismatch: source-vocab.json")
    vocabulary = json.loads((root / name).read_text(encoding="utf-8"))
    size = manifest["vocabSize"]
    if (not isinstance(vocabulary, dict) or len(vocabulary) != size
            or any(not isinstance(piece, str) or type(token_id) is not int or not 0 <= token_id < size
                   for piece, token_id in vocabulary.items())
            or len(set(vocabulary.values())) != size):
        raise ValueError("Invalid canonical translation vocabulary")
    if (vocabulary.get("</s>") != manifest["eosId"]
            or vocabulary.get("<pad>") != manifest["padId"]
            or vocabulary.get("<unk>") in (None, manifest["eosId"], manifest["padId"])):
        raise ValueError("Canonical translation vocabulary special tokens do not match")
    for token_id, (piece, _) in enumerate(source_configuration["model"]["vocab"]):
        if piece not in ("<s>", "<NIL>") and piece in vocabulary and vocabulary[piece] != token_id:
            raise ValueError("Canonical translation vocabulary conflicts with known source IDs")
    return vocabulary


class LocalTranslator:
    def __init__(self, model_root: Path, verification_cache=None):
        root = Path(model_root) / "translation"
        manifest_path = root / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError("本地中文翻译组件缺失，请检查模型目录；英文语义检索仍可使用")
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if self.manifest.get("version") != 1 or self.manifest.get("model") != "Helsinki-NLP/opus-mt-zh-en":
            raise ValueError("Unsupported translation model contract")
        for name in ("encoder.onnx", "decoder.onnx", "tokenizer-source.json", "tokenizer-target.json"):
            if cached_digest(root / name, verification_cache, digest) != self.manifest["files"].get(name):
                raise ValueError(f"Translation model checksum mismatch: {name}")
        self.source = Tokenizer.from_file(str(root / "tokenizer-source.json"))
        source_configuration = json.loads((root / "tokenizer-source.json").read_text(encoding="utf-8"))
        self.source_unknown_id = source_configuration["model"]["unk_id"]
        self.source_vocabulary = load_source_vocabulary(root, self.manifest, source_configuration, verification_cache)
        self.target = Tokenizer.from_file(str(root / "tokenizer-target.json"))
        target_vocabulary = json.loads((root / "tokenizer-target.json").read_text(encoding="utf-8"))["model"]["vocab"]
        self.forbidden_ids = np.asarray([index for index, (token, _) in enumerate(target_vocabulary) if token in ("<NIL>", "<s>")], dtype=np.int64)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.encoder, self.decoder = cpu_session_pair(root / "encoder.onnx", root / "decoder.onnx", options)

    @lru_cache(maxsize=128)
    def translate(self, text: str) -> str:
        text = text.strip()
        if not text or not contains_chinese(text):
            return text
        if len(text) > 2048:
            raise ValueError("中文描述过长，请缩短后重试")
        encoded = self.source.encode(text)
        if self.source_vocabulary is None:
            tokens = encoded.ids
            unsupported = self.source_unknown_id in tokens
        else:
            tokens = [self.source_vocabulary.get(piece, self.source_vocabulary.get("<unk>")) for piece in encoded.tokens]
            invalid = {None, self.manifest["eosId"], self.manifest["padId"]}
            unsupported = any(token in invalid for token in tokens)
        if unsupported:
            raise ValueError("中文描述包含本地翻译词表无法识别的字符，请改写描述或使用英文")
        eos = self.manifest["eosId"]
        if not tokens or tokens[-1] != eos:
            tokens.append(eos)
        if len(tokens) > self.manifest["maxSourceTokens"]:
            raise ValueError("中文描述超过翻译长度限制，请缩短后重试")
        hidden = self.encoder.run(None, {"input_ids": np.asarray([tokens], dtype=np.int64)})[0]
        def decode(ids, memory):
            checkpoint()
            result = self.decoder.run(None, {"decoder_ids": ids, "encoder_hidden": memory})[0]
            checkpoint()
            return result
        result_ids = native_beam_decode(decode, hidden, start_id=self.manifest["startId"], eos_id=eos, pad_id=self.manifest["padId"], exp_terms=exp_terms)
        result = self.target.decode(result_ids, skip_special_tokens=True).strip()
        if not result or contains_chinese(result):
            raise ValueError("中文翻译未产生有效英文描述，请修改描述或使用英文")
        return result

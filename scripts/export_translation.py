import argparse
import json
import math
import shutil
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch
from safetensors.torch import load_file
from torch import nn
from torch.nn import functional as functional

from sfx_model_kit.desktop_store import digest
from sfx_model_kit.translation import load_source_vocabulary


class Attention(nn.Module):
    def __init__(self, weights, prefix):
        super().__init__()
        for name in ("q_proj", "k_proj", "v_proj", "out_proj"):
            layer = nn.Linear(512, 512)
            layer.weight.data.copy_(weights[f"{prefix}.{name}.weight"])
            layer.bias.data.copy_(weights[f"{prefix}.{name}.bias"])
            setattr(self, name, layer)

    def forward(self, hidden, memory, causal=False):
        batch, length, _ = hidden.shape
        memory_length = memory.shape[1]
        query = self.q_proj(hidden).reshape(batch, length, 8, 64).transpose(1, 2) / 8.0
        key = self.k_proj(memory).reshape(batch, memory_length, 8, 64).transpose(1, 2)
        value = self.v_proj(memory).reshape(batch, memory_length, 8, 64).transpose(1, 2)
        scores = query @ key.transpose(-2, -1)
        if causal:
            mask = torch.arange(memory_length, device=hidden.device)[None, :] > torch.arange(length, device=hidden.device)[:, None]
            scores = scores.masked_fill(mask, -10000.0)
        attended = (scores.softmax(dim=-1) @ value).transpose(1, 2).reshape(batch, length, 512)
        return self.out_proj(attended)


class Layer(nn.Module):
    def __init__(self, weights, prefix, decoder):
        super().__init__()
        self.decoder = decoder
        self.self_attn = Attention(weights, f"{prefix}.self_attn")
        norms = ["self_attn_layer_norm", "final_layer_norm"]
        if decoder:
            self.encoder_attn = Attention(weights, f"{prefix}.encoder_attn")
            norms.append("encoder_attn_layer_norm")
        for name in norms:
            layer = nn.LayerNorm(512, eps=1e-5)
            layer.weight.data.copy_(weights[f"{prefix}.{name}.weight"])
            layer.bias.data.copy_(weights[f"{prefix}.{name}.bias"])
            setattr(self, name, layer)
        self.fc1 = nn.Linear(512, 2048)
        self.fc2 = nn.Linear(2048, 512)
        for name in ("fc1", "fc2"):
            getattr(self, name).weight.data.copy_(weights[f"{prefix}.{name}.weight"])
            getattr(self, name).bias.data.copy_(weights[f"{prefix}.{name}.bias"])

    def forward(self, hidden, memory=None):
        hidden = self.self_attn_layer_norm(hidden + self.self_attn(hidden, hidden, self.decoder))
        if self.decoder:
            hidden = self.encoder_attn_layer_norm(hidden + self.encoder_attn(hidden, memory))
        return self.final_layer_norm(hidden + self.fc2(functional.silu(self.fc1(hidden))))


class Encoder(nn.Module):
    def __init__(self, weights):
        super().__init__()
        self.embedding = nn.Embedding.from_pretrained(weights["model.shared.weight"].float())
        self.positions = nn.Embedding.from_pretrained(weights["model.encoder.embed_positions.weight"].float())
        self.layers = nn.ModuleList([Layer(weights, f"model.encoder.layers.{index}", False) for index in range(6)])

    def forward(self, input_ids):
        hidden = self.embedding(input_ids) * math.sqrt(512) + self.positions(torch.arange(input_ids.shape[1]))
        for layer in self.layers:
            hidden = layer(hidden)
        return hidden


class Decoder(nn.Module):
    def __init__(self, weights):
        super().__init__()
        self.embedding = nn.Embedding.from_pretrained(weights["model.shared.weight"].float())
        self.positions = nn.Embedding.from_pretrained(weights["model.decoder.embed_positions.weight"].float())
        self.layers = nn.ModuleList([Layer(weights, f"model.decoder.layers.{index}", True) for index in range(6)])
        self.register_buffer("bias", weights["final_logits_bias"].float())

    def forward(self, decoder_ids, encoder_hidden):
        hidden = self.embedding(decoder_ids) * math.sqrt(512) + self.positions(torch.arange(decoder_ids.shape[1]))
        for layer in self.layers:
            hidden = layer(hidden, encoder_hidden)
        return hidden[:, -1] @ self.embedding.weight.T + self.bias


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("D:/soundseeker/models/zh-marian"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--source-vocabulary", type=Path)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    output = args.output or project / "models/translation"
    if args.source_vocabulary is not None and not args.source_vocabulary.is_file():
        raise FileNotFoundError(args.source_vocabulary)
    output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    weights = load_file(args.source / "model.safetensors")
    encoder = Encoder(weights).eval()
    decoder = Decoder(weights).eval()
    ids = torch.tensor([[3267, 32346, 11680, 2875, 0]], dtype=torch.int64)
    with torch.inference_mode():
        hidden = encoder(ids)
        torch.onnx.export(encoder, (ids,), str(output / "encoder.onnx"), input_names=["input_ids"], output_names=["encoder_hidden"],
                          dynamic_axes={"input_ids": {0: "batch", 1: "source_length"}, "encoder_hidden": {0: "batch", 1: "source_length"}}, opset_version=17, dynamo=False)
        torch.onnx.export(decoder, (torch.tensor([[65000, 3, 54]]), hidden), str(output / "decoder.onnx"),
                          input_names=["decoder_ids", "encoder_hidden"], output_names=["logits"],
                          dynamic_axes={"decoder_ids": {0: "batch", 1: "target_length"}, "encoder_hidden": {0: "batch", 1: "source_length"}, "logits": {0: "batch"}}, opset_version=17, dynamo=False)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    encoder_session = ort.InferenceSession(str(output / "encoder.onnx"), options, providers=["CPUExecutionProvider"])
    decoder_session = ort.InferenceSession(str(output / "decoder.onnx"), options, providers=["CPUExecutionProvider"])
    checks = []
    for batch, source_length, target_length in [(1, 5, 1), (1, 12, 8), (4, 9, 17)]:
        source_ids = torch.randint(1, 30000, (batch, source_length))
        target_ids = torch.randint(1, 30000, (batch, target_length))
        with torch.inference_mode():
            expected_hidden = encoder(source_ids).numpy()
            expected_logits = decoder(target_ids, torch.from_numpy(expected_hidden)).numpy()
        actual_hidden = encoder_session.run(None, {"input_ids": source_ids.numpy()})[0]
        actual_logits = decoder_session.run(None, {"decoder_ids": target_ids.numpy(), "encoder_hidden": actual_hidden})[0]
        np.testing.assert_allclose(actual_hidden, expected_hidden, rtol=.003, atol=.003)
        np.testing.assert_allclose(actual_logits, expected_logits, rtol=.003, atol=.003)
        checks.append({"batch": batch, "sourceLength": source_length, "targetLength": target_length,
                       "maxLogitError": float(np.max(np.abs(expected_logits - actual_logits)))})
    for name in ("tokenizer-source.json", "tokenizer-target.json"):
        shutil.copyfile(args.source / name, output / name)
    files = {name: digest(output / name) for name in ("encoder.onnx", "decoder.onnx", "tokenizer-source.json", "tokenizer-target.json")}
    vocabulary_path = output / "source-vocab.json"
    if args.source_vocabulary is not None and args.source_vocabulary.resolve() != vocabulary_path.resolve():
        shutil.copyfile(args.source_vocabulary, vocabulary_path)
    if vocabulary_path.is_file():
        files[vocabulary_path.name] = digest(vocabulary_path)
    manifest = {"version": 1, "architecture": "MarianMT", "model": "Helsinki-NLP/opus-mt-zh-en", "configSource": "https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/blob/main/config.json",
                "sourceWeightsSha256": digest(args.source / "model.safetensors"), "vocabSize": 65001, "startId": 65000,
                "padId": 65000, "eosId": 0, "maxSourceTokens": 256, "maxTargetTokens": 96, "beamSize": 4, "files": files, "onnxParity": checks}
    load_source_vocabulary(output, manifest, json.loads((output / "tokenizer-source.json").read_text(encoding="utf-8")))
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest), flush=True)


if __name__ == "__main__":
    main()

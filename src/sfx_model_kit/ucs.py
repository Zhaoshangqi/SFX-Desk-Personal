from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import onnxruntime as ort

from .paths import ModelPaths, resolve_model_root
from .runtime import normalize_rows


class UCSModels:
    def __init__(
        self,
        model_root: str | Path | None = None,
        providers: Sequence[str] | None = None,
    ) -> None:
        self.paths = ModelPaths.from_root(resolve_model_root(model_root))
        self.paths.validate()
        available = ort.get_available_providers()
        selected = list(providers) if providers is not None else ["CPUExecutionProvider"]
        self.providers = [provider for provider in selected if provider in available]
        if not self.providers:
            self.providers = ["CPUExecutionProvider"]
        labels_payload = json.loads(self.paths.ucs_labels.read_text(encoding="utf-8"))
        dictionary_payload = json.loads(
            self.paths.ucs_dictionary.read_text(encoding="utf-8")
        )
        self.labels: list[str] = labels_payload["labels"]
        self.entries: list[dict[str, Any]] = dictionary_payload["entries"]
        self.entry_by_catid = {entry["catid"]: entry for entry in self.entries}
        self.pool_meta = json.loads(self.paths.ucs_pool_meta.read_text(encoding="utf-8"))
        self.pool_vectors = normalize_rows(
            np.load(self.paths.ucs_pool_vectors, mmap_mode="r")
        )
        self.pool_catids: list[str] = self.pool_meta["catid_order"]
        if self.pool_vectors.shape != (len(self.pool_catids), 512):
            raise ValueError(
                f"Unexpected UCS pool shape: {self.pool_vectors.shape}"
            )
        self.numpy_weights = (
            np.load(self.paths.ucs_classifier_weights)
            if self.paths.ucs_classifier_weights.is_file()
            else None
        )
        self._classifier_session: ort.InferenceSession | None = None

    @property
    def classifier_session(self) -> ort.InferenceSession:
        if self._classifier_session is None:
            self._classifier_session = ort.InferenceSession(
                str(self.paths.ucs_classifier), providers=self.providers
            )
        return self._classifier_session

    def _result(self, catid: str, score: float, score_name: str) -> dict[str, Any]:
        entry = self.entry_by_catid.get(catid, {})
        return {
            "catid": catid,
            "category_en": entry.get("cat_en", ""),
            "subcategory_en": entry.get("sub_en", ""),
            "category_zh": entry.get("cat_zh", ""),
            "subcategory_zh": entry.get("sub_zh", ""),
            "explanation": entry.get("explanation", ""),
            score_name: float(score),
        }

    def classifier_logits_numpy(self, embeddings: np.ndarray) -> np.ndarray:
        if self.numpy_weights is None:
            raise FileNotFoundError(
                "Pure NumPy weights are missing. Run scripts/export_ucs_classifier.py."
            )
        activations = normalize_rows(embeddings)
        layer_names = ("mlp.0", "mlp.4", "mlp.8", "mlp.12")
        for layer_position, layer_name in enumerate(layer_names):
            weight = self.numpy_weights[f"{layer_name}.weight"]
            bias = self.numpy_weights[f"{layer_name}.bias"]
            activations = activations @ weight.T + bias
            if layer_position < len(layer_names) - 1:
                activations = np.where(
                    activations >= 0.0, activations, activations * 0.1
                )
        return np.ascontiguousarray(activations, dtype=np.float32)

    def classify(
        self,
        embeddings: np.ndarray,
        top_k: int = 10,
        backend: str = "onnx",
    ) -> list[list[dict[str, Any]]]:
        rows = normalize_rows(embeddings)
        if backend == "numpy":
            logits = self.classifier_logits_numpy(rows)
        elif backend == "onnx":
            logits = self.classifier_session.run(["logits"], {"embedding": rows})[0]
        else:
            raise ValueError("backend must be 'onnx' or 'numpy'")
        shifted = logits - logits.max(axis=1, keepdims=True)
        probabilities = np.exp(shifted)
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        result_batches: list[list[dict[str, Any]]] = []
        limit = max(1, min(top_k, len(self.labels)))
        for probability_row in probabilities:
            top_indices = np.argsort(probability_row)[-limit:][::-1]
            result_batches.append(
                [
                    self._result(
                        self.labels[int(index)],
                        float(probability_row[index]),
                        "confidence",
                    )
                    for index in top_indices
                ]
            )
        return result_batches

    def match_prototypes(
        self, embeddings: np.ndarray, top_k: int = 10
    ) -> list[list[dict[str, Any]]]:
        rows = normalize_rows(embeddings)
        scores = rows @ self.pool_vectors.T
        result_batches: list[list[dict[str, Any]]] = []
        limit = max(1, min(top_k, len(self.pool_catids)))
        for score_row in scores:
            top_indices = np.argsort(score_row)[-limit:][::-1]
            result_batches.append(
                [
                    self._result(
                        self.pool_catids[int(index)],
                        float(score_row[index]),
                        "cosine_similarity",
                    )
                    for index in top_indices
                ]
            )
        return result_batches

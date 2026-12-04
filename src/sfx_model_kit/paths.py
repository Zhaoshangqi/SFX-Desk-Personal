from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class ModelPaths:
    root: Path

    @classmethod
    def from_root(cls, root: str | Path) -> "ModelPaths":
        return cls(Path(root).expanduser().resolve())

    @property
    def audio_encoder(self) -> Path:
        return self.root / "onnx" / "quantized" / "clap_audio_encoder_f32.onnx"

    @property
    def text_encoder(self) -> Path:
        return self.root / "onnx" / "quantized" / "clap_text_encoder_f16.onnx"

    @property
    def ucs_classifier(self) -> Path:
        return self.root / "onnx" / "quantized" / "ucs_classifier_f32.onnx"

    @property
    def ucs_labels(self) -> Path:
        return self.root / "onnx" / "quantized" / "ucs_classifier_labels.json"

    @property
    def ucs_classifier_weights(self) -> Path:
        return self.root / "onnx" / "quantized" / "ucs_classifier_weights.npz"

    @property
    def text_tokenizer(self) -> Path:
        return self.root / "tokenizer" / "roberta-base" / "tokenizer.json"

    @property
    def ucs_dictionary(self) -> Path:
        return self.root / "listening_mirror" / "ucs_dictionary.json"

    @property
    def ucs_pool_vectors(self) -> Path:
        return self.root / "listening_mirror" / "pool_vectors.npy"

    @property
    def ucs_pool_meta(self) -> Path:
        return self.root / "listening_mirror" / "pool_meta.json"

    def required_files(self) -> tuple[Path, ...]:
        return (
            self.audio_encoder,
            self.text_encoder,
            self.ucs_classifier,
            self.ucs_labels,
            self.text_tokenizer,
            self.ucs_dictionary,
            self.ucs_pool_vectors,
            self.ucs_pool_meta,
        )

    def validate(self) -> None:
        missing = [path for path in self.required_files() if not path.is_file()]
        if missing:
            formatted = "\n".join(str(path) for path in missing)
            raise FileNotFoundError(f"Missing model files:\n{formatted}")


def resolve_model_root(explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        model_root = Path(explicit).expanduser().resolve()
        ModelPaths.from_root(model_root).validate()
        return model_root

    environment_root = os.environ.get("SFX_MODEL_ROOT")
    project_root = Path(__file__).resolve().parents[2]
    candidates = [
        Path(environment_root).expanduser() if environment_root else None,
        project_root / "models",
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        resolved = candidate.resolve()
        try:
            ModelPaths.from_root(resolved).validate()
        except FileNotFoundError:
            continue
        return resolved
    raise FileNotFoundError(
        "No complete model directory found. Run scripts/extract_models.py or set SFX_MODEL_ROOT."
    )

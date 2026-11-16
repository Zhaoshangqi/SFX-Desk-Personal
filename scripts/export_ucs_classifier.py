from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import numpy_helper

from sfx_model_kit.paths import ModelPaths, resolve_model_root


WEIGHT_NAMES = (
    "mlp.0.weight",
    "mlp.0.bias",
    "mlp.4.weight",
    "mlp.4.bias",
    "mlp.8.weight",
    "mlp.8.bias",
    "mlp.12.weight",
    "mlp.12.bias",
)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="Export the UCS ONNX classifier as pure NumPy weights"
    )
    parser.add_argument("--model-root")
    arguments = parser.parse_args()
    paths = ModelPaths.from_root(resolve_model_root(arguments.model_root))
    model = onnx.load(str(paths.ucs_classifier), load_external_data=False)
    initializers = {
        initializer.name: numpy_helper.to_array(initializer)
        for initializer in model.graph.initializer
    }
    missing = [name for name in WEIGHT_NAMES if name not in initializers]
    if missing:
        raise KeyError(f"Missing classifier tensors: {missing}")
    weights = {
        name: np.ascontiguousarray(initializers[name], dtype=np.float32)
        for name in WEIGHT_NAMES
    }
    destination = paths.ucs_classifier_weights
    np.savez(destination, **weights)
    metadata = {
        "schema_version": 1,
        "source": str(paths.ucs_classifier),
        "normalization": "L2 over embedding dimension",
        "architecture": [512, 512, 512, 512, 753],
        "hidden_activation": "LeakyReLU(alpha=0.1)",
        "output": "logits in ucs_classifier_labels.json order",
        "tensors": {
            name: {"shape": list(value.shape), "dtype": str(value.dtype)}
            for name, value in weights.items()
        },
    }
    destination.with_suffix(".json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(destination)


if __name__ == "__main__":
    main()

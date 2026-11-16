from __future__ import annotations

import argparse
import gc
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import onnx

from sfx_model_kit.paths import ModelPaths, resolve_model_root


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tensor_shape(value_info: onnx.ValueInfoProto) -> list[int | str]:
    return [
        dimension.dim_param or int(dimension.dim_value)
        for dimension in value_info.type.tensor_type.shape.dim
    ]


def inspect_onnx(path: Path) -> dict[str, object]:
    model = onnx.load(str(path), load_external_data=False)
    initializer_names = [initializer.name for initializer in model.graph.initializer]
    node_names = [node.name for node in model.graph.node]
    lora_references = [
        name
        for name in initializer_names + node_names
        if "lora" in name.lower()
    ]
    report: dict[str, object] = {
        "path": str(path),
        "size": path.stat().st_size,
        "sha256": sha256(path),
        "ir_version": model.ir_version,
        "opsets": [
            {"domain": opset.domain, "version": opset.version}
            for opset in model.opset_import
        ],
        "inputs": [
            {
                "name": value.name,
                "dtype": onnx.TensorProto.DataType.Name(
                    value.type.tensor_type.elem_type
                ),
                "shape": tensor_shape(value),
            }
            for value in model.graph.input
        ],
        "outputs": [
            {
                "name": value.name,
                "dtype": onnx.TensorProto.DataType.Name(
                    value.type.tensor_type.elem_type
                ),
                "shape": tensor_shape(value),
            }
            for value in model.graph.output
        ],
        "node_count": len(model.graph.node),
        "initializer_count": len(model.graph.initializer),
        "operators": dict(sorted(Counter(node.op_type for node in model.graph.node).items())),
        "lora_graph_references": lora_references,
        "lora_status": "separate" if lora_references else "merged_or_folded",
    }
    del model
    gc.collect()
    return report


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Inspect extracted ONNX models")
    parser.add_argument("--model-root")
    parser.add_argument(
        "--output", default=str(project_root / "reports" / "model_report.json")
    )
    arguments = parser.parse_args()
    paths = ModelPaths.from_root(resolve_model_root(arguments.model_root))
    report = {
        "embedding_space_id": "clap-lora-v3",
        "models": {
            "audio_encoder": inspect_onnx(paths.audio_encoder),
            "text_encoder": inspect_onnx(paths.text_encoder),
            "ucs_classifier": inspect_onnx(paths.ucs_classifier),
        },
    }
    pool_vectors = np.load(paths.ucs_pool_vectors, mmap_mode="r")
    norms = np.linalg.norm(pool_vectors, axis=1)
    report["ucs_prototype_pool"] = {
        "path": str(paths.ucs_pool_vectors),
        "shape": list(pool_vectors.shape),
        "dtype": str(pool_vectors.dtype),
        "norm_min": float(norms.min()),
        "norm_max": float(norms.max()),
        "norm_mean": float(norms.mean()),
    }
    output = Path(arguments.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()


from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

from .index import VectorIndex, build_index
from .paths import resolve_model_root
from .runtime import ClapRuntime
from .ucs import UCSModels


def print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def save_embedding(embedding: np.ndarray, output: str | None) -> None:
    if output:
        destination = Path(output).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        np.save(destination, embedding)
        print_json({"shape": list(embedding.shape), "output": str(destination)})
    else:
        print_json(
            {
                "shape": list(embedding.shape),
                "dtype": str(embedding.dtype),
                "norm": float(np.linalg.norm(embedding[0])),
                "preview": embedding[0, :8].tolist(),
            }
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the extracted SFX CLAP and UCS models locally"
    )
    parser.add_argument("--model-root", help="Extracted model directory")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="Show runtime and model information")

    text_parser = subparsers.add_parser("embed-text", help="Embed English text")
    text_parser.add_argument("text")
    text_parser.add_argument("--output")

    audio_parser = subparsers.add_parser("embed-audio", help="Embed an audio file")
    audio_parser.add_argument("audio")
    audio_parser.add_argument("--output")

    classify_parser = subparsers.add_parser("classify", help="Classify audio into UCS")
    classify_parser.add_argument("audio")
    classify_parser.add_argument("--top-k", type=int, default=10)
    classify_parser.add_argument("--backend", choices=("onnx", "numpy"), default="onnx")

    match_parser = subparsers.add_parser(
        "match-ucs", help="Match English text to UCS category prototypes"
    )
    match_parser.add_argument("text")
    match_parser.add_argument("--top-k", type=int, default=10)

    index_parser = subparsers.add_parser("index", help="Build a local vector index")
    index_parser.add_argument("source")
    index_parser.add_argument("output")
    index_parser.add_argument("--no-recursive", action="store_true")
    index_parser.add_argument("--overwrite", action="store_true")

    search_text_parser = subparsers.add_parser(
        "search-text", help="Search an index with English text"
    )
    search_text_parser.add_argument("index")
    search_text_parser.add_argument("query")
    search_text_parser.add_argument("--top-k", type=int, default=20)

    search_audio_parser = subparsers.add_parser(
        "search-audio", help="Search an index with an audio example"
    )
    search_audio_parser.add_argument("index")
    search_audio_parser.add_argument("audio")
    search_audio_parser.add_argument("--top-k", type=int, default=20)
    return parser


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    arguments = build_parser().parse_args()
    model_root = resolve_model_root(arguments.model_root)

    if arguments.command == "info":
        print_json(
            {
                "model_root": str(model_root),
                "embedding_space_id": "clap-lora-v3",
                "embedding_dimension": 512,
                "audio_input": {"sample_rate": 48000, "seconds": 10},
                "text_input_tokens": 77,
                "available_providers": ort.get_available_providers(),
            }
        )
        return

    runtime = ClapRuntime(model_root)
    if arguments.command == "embed-text":
        save_embedding(runtime.embed_text(arguments.text), arguments.output)
    elif arguments.command == "embed-audio":
        save_embedding(runtime.embed_audio(arguments.audio), arguments.output)
    elif arguments.command == "classify":
        ucs_models = UCSModels(model_root, providers=runtime.providers)
        print_json(
            ucs_models.classify(
                runtime.embed_audio(arguments.audio),
                arguments.top_k,
                backend=arguments.backend,
            )[0]
        )
    elif arguments.command == "match-ucs":
        ucs_models = UCSModels(model_root, providers=runtime.providers)
        print_json(ucs_models.match_prototypes(runtime.embed_text(arguments.text), arguments.top_k)[0])
    elif arguments.command == "index":
        def progress(
            position: int, total: int, path: Path, error_message: str | None
        ) -> None:
            if position == total or position % 10 == 0 or error_message is not None:
                status = f"ERROR {error_message}" if error_message else "OK"
                print(f"[{position}/{total}] {status} {path}")

        print_json(
            build_index(
                arguments.source,
                arguments.output,
                runtime,
                recursive=not arguments.no_recursive,
                overwrite=arguments.overwrite,
                progress=progress,
            )
        )
    elif arguments.command == "search-text":
        index = VectorIndex(arguments.index)
        print_json(
            [hit.as_dict() for hit in index.search_text(runtime, arguments.query, arguments.top_k)]
        )
    elif arguments.command == "search-audio":
        index = VectorIndex(arguments.index)
        print_json(
            [hit.as_dict() for hit in index.search_audio(runtime, arguments.audio, arguments.top_k)]
        )


if __name__ == "__main__":
    main()

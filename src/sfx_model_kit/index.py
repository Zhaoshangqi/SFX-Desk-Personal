from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from .runtime import ClapRuntime, normalize_rows


AUDIO_EXTENSIONS = {
    ".aif",
    ".aiff",
    ".aac",
    ".bwf",
    ".flac",
    ".m4a",
    ".mp3",
    ".ogg",
    ".opus",
    ".wav",
    ".wma",
}


@dataclass(frozen=True)
class SearchHit:
    path: str
    score: float

    def as_dict(self) -> dict[str, object]:
        return {"path": self.path, "score": self.score}


class VectorIndex:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        embeddings_path = self.root / "embeddings.npy"
        files_path = self.root / "files.json"
        self.embeddings = np.load(embeddings_path, mmap_mode="r")
        self.files: list[dict[str, object]] = json.loads(
            files_path.read_text(encoding="utf-8")
        )
        if self.embeddings.ndim != 2 or self.embeddings.shape[1] != 512:
            raise ValueError(f"Unexpected index shape: {self.embeddings.shape}")
        if self.embeddings.shape[0] != len(self.files):
            raise ValueError("Index embeddings and file metadata have different lengths")

    def search_embedding(self, embedding: np.ndarray, top_k: int = 20) -> list[SearchHit]:
        query = normalize_rows(embedding)[0]
        scores = np.asarray(self.embeddings @ query, dtype=np.float32)
        limit = max(1, min(top_k, scores.size))
        top_indices = np.argpartition(scores, -limit)[-limit:]
        ordered = top_indices[np.argsort(scores[top_indices])[::-1]]
        return [
            SearchHit(
                path=str(self.files[int(index)]["path"]),
                score=float(scores[index]),
            )
            for index in ordered
        ]

    def search_text(
        self, runtime: ClapRuntime, query: str, top_k: int = 20
    ) -> list[SearchHit]:
        return self.search_embedding(runtime.embed_text(query), top_k=top_k)

    def search_audio(
        self, runtime: ClapRuntime, audio_path: str | Path, top_k: int = 20
    ) -> list[SearchHit]:
        return self.search_embedding(runtime.embed_audio(audio_path), top_k=top_k)


def discover_audio_files(root: str | Path, recursive: bool = True) -> list[Path]:
    source_root = Path(root).expanduser().resolve()
    iterator: Iterable[Path] = source_root.rglob("*") if recursive else source_root.glob("*")
    return sorted(
        path for path in iterator if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    )


def build_index(
    source_root: str | Path,
    output_root: str | Path,
    runtime: ClapRuntime,
    recursive: bool = True,
    overwrite: bool = False,
    progress: Callable[[int, int, Path, str | None], None] | None = None,
) -> dict[str, object]:
    audio_files = discover_audio_files(source_root, recursive=recursive)
    if not audio_files:
        raise FileNotFoundError(f"No supported audio files found under {source_root}")

    destination = Path(output_root).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    managed_files = [
        destination / "embeddings.npy",
        destination / "files.json",
        destination / "index_meta.json",
        destination / "failures.json",
    ]
    if not overwrite and any(path.exists() for path in managed_files):
        raise FileExistsError(
            f"Index already exists at {destination}; pass overwrite=True to replace it"
        )

    embeddings: list[np.ndarray] = []
    files: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []
    total = len(audio_files)
    for position, audio_path in enumerate(audio_files, start=1):
        error_message: str | None = None
        try:
            embedding = runtime.embed_audio(audio_path)[0]
            file_stat = audio_path.stat()
            embeddings.append(embedding)
            files.append(
                {
                    "path": str(audio_path),
                    "size": file_stat.st_size,
                    "mtime_ns": file_stat.st_mtime_ns,
                }
            )
        except Exception as error:
            error_message = str(error)
            failures.append({"path": str(audio_path), "error": error_message})
        if progress is not None:
            progress(position, total, audio_path, error_message)

    if not embeddings:
        raise RuntimeError("All audio files failed to encode")
    embedding_matrix = normalize_rows(np.asarray(embeddings, dtype=np.float32))
    np.save(destination / "embeddings.npy", embedding_matrix)
    (destination / "files.json").write_text(
        json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (destination / "failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    metadata: dict[str, object] = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_root": str(Path(source_root).expanduser().resolve()),
        "embedding_space_id": "clap-lora-v3",
        "embedding_dimension": int(embedding_matrix.shape[1]),
        "file_count": len(files),
        "failure_count": len(failures),
    }
    (destination / "index_meta.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return metadata

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


CORE_FILES = (
    "onnx/quantized/clap_audio_encoder_f32.onnx",
    "onnx/quantized/clap_text_encoder_f16.onnx",
    "onnx/quantized/ucs_classifier_f32.onnx",
    "onnx/quantized/ucs_classifier_labels.json",
    "tokenizer/roberta-base/config.json",
    "tokenizer/roberta-base/merges.txt",
    "tokenizer/roberta-base/tokenizer.json",
    "tokenizer/roberta-base/tokenizer_config.json",
    "tokenizer/roberta-base/vocab.json",
    "listening_mirror/pool_meta.json",
    "listening_mirror/pool_vectors.npy",
    "listening_mirror/ucs_dictionary.json",
    "seed_components.json",
)

TRANSLATOR_FILES = (
    "zh-marian/model.safetensors",
    "zh-marian/tokenizer-source.json",
    "zh-marian/tokenizer-target.json",
)

FFMPEG_FILES = (
    "avcodec-61.dll",
    "avdevice-61.dll",
    "avfilter-10.dll",
    "avformat-61.dll",
    "avutil-59.dll",
    "FFmpeg-LICENSE.txt",
    "ffmpeg.exe",
    "swresample-5.dll",
    "swscale-8.dll",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_file(source: Path, destination: Path, force: bool) -> dict[str, object]:
    source_hash = sha256(source)
    if destination.exists():
        destination_hash = sha256(destination)
        if destination_hash == source_hash:
            return {
                "path": destination.as_posix(),
                "size": destination.stat().st_size,
                "sha256": destination_hash,
                "status": "verified",
            }
        if not force:
            raise FileExistsError(
                f"Destination differs from source: {destination}. Pass --force to replace it."
            )
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    destination_hash = sha256(destination)
    if destination_hash != source_hash:
        raise IOError(f"Checksum mismatch after copying {source}")
    return {
        "path": destination.as_posix(),
        "size": destination.stat().st_size,
        "sha256": destination_hash,
        "status": "copied",
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Extract reusable model artifacts")
    parser.add_argument("--source", default=r"D:\soundseeker\models")
    parser.add_argument("--target", default=str(project_root / "models"))
    parser.add_argument("--include-translator", action="store_true")
    parser.add_argument("--skip-ffmpeg", action="store_true")
    parser.add_argument("--force", action="store_true")
    arguments = parser.parse_args()

    source_root = Path(arguments.source).expanduser().resolve()
    target_root = Path(arguments.target).expanduser().resolve()
    relative_files = list(CORE_FILES)
    if arguments.include_translator:
        relative_files.extend(TRANSLATOR_FILES)

    records: list[dict[str, object]] = []
    for relative_name in relative_files:
        source = source_root / relative_name
        if not source.is_file():
            raise FileNotFoundError(source)
        destination = target_root / relative_name
        record = copy_file(source, destination, force=arguments.force)
        record["relative_path"] = Path(relative_name).as_posix()
        record["source"] = str(source)
        records.append(record)
        print(f"{record['status']}: {relative_name}")

    if not arguments.skip_ffmpeg:
        ffmpeg_root = source_root.parent / "ffmpeg-bundle"
        for filename in FFMPEG_FILES:
            source = ffmpeg_root / filename
            if not source.is_file():
                raise FileNotFoundError(source)
            relative_name = Path("tools") / "ffmpeg" / filename
            destination = target_root / relative_name
            record = copy_file(source, destination, force=arguments.force)
            record["relative_path"] = relative_name.as_posix()
            record["source"] = str(source)
            records.append(record)
            print(f"{record['status']}: {relative_name.as_posix()}")

    license_source = source_root.parent / "LICENSES" / "models.txt"
    if license_source.is_file():
        license_record = copy_file(
            license_source,
            target_root / "LICENSES" / "models.txt",
            force=arguments.force,
        )
        license_record["relative_path"] = "LICENSES/models.txt"
        license_record["source"] = str(license_source)
        records.append(license_record)

    manifest = {
        "schema_version": 2,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "personal local reuse",
        "source_root": str(source_root),
        "embedding_space_id": "clap-lora-v3",
        "files": records,
    }
    manifest_path = target_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"manifest: {manifest_path}")


if __name__ == "__main__":
    main()

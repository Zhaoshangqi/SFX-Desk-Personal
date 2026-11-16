from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Verify extracted model artifacts")
    parser.add_argument("--model-root", default=str(project_root / "models"))
    parser.add_argument("--against-source", action="store_true")
    arguments = parser.parse_args()

    model_root = Path(arguments.model_root).expanduser().resolve()
    manifest_path = model_root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    failures: list[str] = []

    for record in manifest["files"]:
        relative_name = record.get("relative_path")
        if relative_name:
            artifact = model_root / str(relative_name)
        else:
            artifact = Path(str(record["path"]))
        expected_size = int(record["size"])
        expected_hash = str(record["sha256"])
        if not artifact.is_file():
            failures.append(f"missing: {artifact}")
            continue
        actual_size = artifact.stat().st_size
        actual_hash = sha256(artifact)
        if actual_size != expected_size or actual_hash != expected_hash:
            failures.append(
                f"mismatch: {artifact} size={actual_size} sha256={actual_hash}"
            )
            continue
        if arguments.against_source:
            source = Path(str(record["source"]))
            if not source.is_file():
                failures.append(f"source missing: {source}")
                continue
            if source.stat().st_size != actual_size or sha256(source) != actual_hash:
                failures.append(f"source differs: {source}")
                continue
        print(f"ok: {artifact.relative_to(model_root).as_posix()}")

    if failures:
        for failure in failures:
            print(f"ERROR: {failure}", file=sys.stderr)
        raise SystemExit(1)
    comparison = " and source files" if arguments.against_source else ""
    print(f"verified {len(manifest['files'])} artifacts{comparison}")


if __name__ == "__main__":
    main()

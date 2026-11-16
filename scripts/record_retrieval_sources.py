import argparse
import hashlib
import json
from pathlib import Path


def source_files(project):
    selected = set()
    for directory, extensions in [("src/sfx_model_kit", {".py", ".sql"}),
                                  ("desktop/src", {".ts", ".tsx", ".css"}),
                                  ("desktop/src-tauri/src", {".rs", ".sql"})]:
        selected.update(path for path in (project / directory).rglob("*")
                        if path.is_file() and path.suffix in extensions and ".test." not in path.name)
    selected.update(project / name for name in ["pyproject.toml", "desktop/package.json", "desktop/package-lock.json",
                    "desktop/src-tauri/Cargo.toml", "desktop/src-tauri/Cargo.lock", "desktop/src-tauri/tauri.conf.json"])
    return {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(selected)}


def main():
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Freeze or check the retrieval candidate's production source hashes")
    parser.add_argument("mode", choices=["create", "check"])
    parser.add_argument("--manifest", type=Path, default=project / "reports/retrieval-source-manifest-2026-09-08.json")
    args = parser.parse_args()
    destination = args.manifest.resolve()
    if not destination.is_relative_to(project / "reports"):
        parser.error("Manifest must remain under this project's reports directory")
    manifest = {"version": 1, "algorithm": "sha256", "files": source_files(project)}
    if args.mode == "create":
        with destination.open("x", encoding="utf-8") as output:
            json.dump(manifest, output, ensure_ascii=False, indent=2)
    else:
        expected = json.loads(destination.read_text(encoding="utf-8"))
        if manifest != expected:
            changed = sorted(name for name in set(manifest["files"]) | set(expected.get("files", {}))
                             if manifest["files"].get(name) != expected.get("files", {}).get(name))
            raise AssertionError(f"Candidate production source changed: {changed}")
    print(json.dumps({"mode": args.mode, "manifest": str(destination), "fileCount": len(manifest["files"]), "matched": True}))


if __name__ == "__main__":
    main()

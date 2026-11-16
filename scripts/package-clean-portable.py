import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile


MODEL_FILES = (
    "onnx/quantized/clap_audio_encoder_f32.onnx",
    "onnx/quantized/clap_text_encoder_f16.onnx",
    "onnx/quantized/ucs_classifier_f32.onnx",
    "onnx/quantized/ucs_classifier_labels.json",
    "onnx/quantized/ucs_classifier_weights.json",
    "onnx/quantized/ucs_classifier_weights.npz",
    "tokenizer/roberta-base/config.json",
    "tokenizer/roberta-base/merges.txt",
    "tokenizer/roberta-base/tokenizer.json",
    "tokenizer/roberta-base/tokenizer_config.json",
    "tokenizer/roberta-base/vocab.json",
    "listening_mirror/pool_meta.json",
    "listening_mirror/pool_vectors.npy",
    "listening_mirror/ucs_dictionary.json",
    "translation/encoder.onnx",
    "translation/decoder.onnx",
    "translation/tokenizer-source.json",
    "translation/tokenizer-target.json",
    "translation/source-vocab.json",
    "translation/manifest.json",
    "tools/ffmpeg/ffmpeg.exe",
    "tools/ffmpeg/avcodec-61.dll",
    "tools/ffmpeg/avdevice-61.dll",
    "tools/ffmpeg/avfilter-10.dll",
    "tools/ffmpeg/avformat-61.dll",
    "tools/ffmpeg/avutil-59.dll",
    "tools/ffmpeg/swresample-5.dll",
    "tools/ffmpeg/swscale-8.dll",
    "tools/ffmpeg/FFmpeg-LICENSE.txt",
    "LICENSES/models.txt",
)
APP_LOCAL_CRT = ("vcruntime140.dll", "vcruntime140_1.dll")
MANIFEST = "package-manifest.json"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def ordinary_path(path):
    path = Path(os.path.abspath(path))
    for ancestor in (path, *path.parents):
        try:
            info = ancestor.lstat()
        except FileNotFoundError:
            continue
        if ancestor.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Reparse points are not allowed: {ancestor}")
    return path


def private_state(path):
    parts = tuple(part.lower() for part in path.parts)
    if "ebwebview" in parts:
        runtime_parts = parts[2:] if parts[:2] == ("resources", "webview2") else parts
        if runtime_parts not in {
            ("ebwebview",), ("ebwebview", "x64"), ("ebwebview", "x86"),
            ("ebwebview", "x64", "embeddedbrowserwebview.dll"),
            ("ebwebview", "x86", "embeddedbrowserwebview.dll"),
        }:
            return True
    return (path.name.lower() in {"data-location.json", ".env", "cookies", "login data", "history", "preferences", "secure preferences", "local state"}
            or path.name.lower().endswith(("-wal", "-shm", "-journal"))
            or path.suffix.lower() in {".sqlite3", ".sqlite", ".db", ".log", ".pem", ".pfx", ".key"}
            or any(part in {"personal-data", ".venv", "__pycache__", "data", "exports", "logs"} for part in parts))


def checked_tree(root):
    root = ordinary_path(root)
    if not root.is_dir():
        raise FileNotFoundError(root)
    result = []
    for current, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = ordinary_path(Path(current) / name)
            relative = path.relative_to(root)
            if private_state(relative):
                raise ValueError(f"Private state is forbidden in runtime inputs: {relative}")
            if path.is_file():
                result.append(path)
    return sorted(result)


def verified_webview_inventory(cabinet, expected_sha256, runtime_version):
    cabinet = ordinary_path(cabinet)
    if os.name == "nt" and cabinet.drive.upper() != "E:":
        raise ValueError("Verified WebView2 extraction must remain on E:")
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", runtime_version):
        raise ValueError("Invalid fixed runtime version")
    tar = str(Path(os.environ["SystemRoot"]) / "System32/tar.exe")
    options = {"check": True, "capture_output": True, "text": True, "encoding": "utf-8",
               "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    with tempfile.TemporaryDirectory(prefix=".webview-verified-", dir=cabinet.parent) as temporary:
        staging = ordinary_path(temporary)
        staged_cabinet = staging / "runtime.cab"
        shutil.copy2(cabinet, staged_cabinet)
        if digest(staged_cabinet) != expected_sha256:
            raise ValueError("Official WebView2 archive checksum mismatch")
        listing = subprocess.run([tar, "-tf", str(staged_cabinet)], timeout=60, **options).stdout.splitlines()
        prefix = f"Microsoft.WebView2.FixedVersionRuntime.{runtime_version}.x64/"
        if not listing or not all(name.startswith(prefix) for name in listing):
            raise ValueError("Fixed runtime archive root mismatch")
        expected_files = set()
        seen = set()
        for name in listing:
            relative_name = name[len(prefix):].removesuffix("/")
            if not relative_name:
                continue
            relative = PurePosixPath(relative_name)
            if (relative.is_absolute() or ".." in relative.parts or "\\" in relative_name
                    or ":" in relative_name or relative.as_posix() != relative_name):
                raise ValueError("Invalid WebView2 archive path")
            if relative_name.casefold() in seen:
                raise ValueError("Duplicate WebView2 archive path")
            seen.add(relative_name.casefold())
            if not name.endswith("/"):
                expected_files.add(relative_name)
        extraction = staging / "expanded"
        extraction.mkdir()
        subprocess.run([tar, "-xf", str(staged_cabinet), "-C", str(extraction)], timeout=300, **options)
        extracted_root = extraction / prefix.removesuffix("/")
        files = checked_tree(extracted_root)
        if {path.relative_to(extracted_root).as_posix() for path in files} != expected_files:
            raise ValueError("Extracted WebView2 archive inventory mismatch")
        return {path.relative_to(extracted_root).as_posix(): {"bytes": path.stat().st_size, "sha256": digest(path)}
                for path in files}


def check_webview_payload(path, receipt):
    path = ordinary_path(path)
    if path.stat().st_size != receipt["bytes"] or digest(path) != receipt["sha256"]:
        raise ValueError(f"WebView2 payload mismatch: {path.name}")


def assemble(*, app, worker, models, webview, destination, readme, license_notes, runtime_version, worker_inventory, webview_inventory):
    destination = ordinary_path(destination)
    if os.name == "nt" and destination.drive.upper() != "E:":
        raise ValueError("Package assembly must remain on E:")
    if destination.exists():
        raise FileExistsError(destination)
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", runtime_version):
        raise ValueError("Invalid fixed runtime version")
    worker, models, webview = map(ordinary_path, (worker, models, webview))
    required = [Path(app), Path(readme), Path(license_notes), worker / "sfx-worker.exe", worker / "_internal/python311.dll",
                *[worker / "_internal" / name for name in APP_LOCAL_CRT],
                *[models / name for name in MODEL_FILES],
                *[webview / name for name in ("msedgewebview2.exe", "msedge.dll", "icudtl.dat", "resources.pak")]]
    for path in required:
        ordinary_path(path)
        if not path.is_file():
            raise FileNotFoundError(path)
    for root in (worker, models, webview):
        if destination.is_relative_to(root) or root.is_relative_to(destination):
            raise ValueError("Output and input directories must not overlap")
    worker_files = checked_tree(worker)
    webview_files = checked_tree(webview)
    for root, files, expected in ((worker, worker_files, worker_inventory), (webview, webview_files, webview_inventory)):
        if {path.relative_to(root).as_posix() for path in files} != set(expected):
            raise ValueError(f"Runtime inventory differs from its build/archive receipt: {root.name}")
    for path in webview_files:
        check_webview_payload(path, webview_inventory[path.relative_to(webview).as_posix()])
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copy2(app, destination / "SFX Desk Personal.exe")
    shutil.copy2(readme, destination / "START-HERE.md")
    shutil.copy2(license_notes, destination / "LICENSE_NOTES.md")
    for source, names, output in ((worker, worker_files, "worker"), (webview, webview_files, "webview2"),
                                  (models, [models / name for name in MODEL_FILES], "models")):
        for path in names:
            target = destination / "resources" / output / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            if output == "webview2":
                check_webview_payload(target, webview_inventory[path.relative_to(source).as_posix()])
    model_root = destination / "resources/models"
    model_manifest = {"schema_version": 2, "purpose": "personal local reuse", "embedding_space_id": "clap-lora-v3",
                      "files": [{"relative_path": name, "size": (model_root / name).stat().st_size,
                                 "sha256": digest(model_root / name), "status": "verified"} for name in MODEL_FILES]}
    (model_root / "manifest.json").write_text(json.dumps(model_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in APP_LOCAL_CRT:
        shutil.copy2(worker / "_internal" / name, destination / name)
    launcher = '@echo off\r\nsetlocal\r\nstart "" "%~dp0SFX Desk Personal.exe"\r\n'
    (destination / "Start-SFX-Desk.cmd").write_bytes(launcher.encode("ascii"))
    manifest = {"version": 1, "product": "SFX Desk Personal", "build": "functional-fixes-20260928-v33",
                "architecture": "x64", "profileIncluded": False, "dataDirectory": "data",
                "webview2Version": runtime_version,
                "webview2Source": "https://developer.microsoft.com/en-us/microsoft-edge/webview2/",
                "crtSource": "Matching Microsoft runtime from bundled Python worker; no system DLLs copied",
                "files": [{"path": path.relative_to(destination).as_posix(), "bytes": path.stat().st_size, "sha256": digest(path)}
                          for path in checked_tree(destination)]}
    (destination / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def verify(root):
    root = ordinary_path(root)
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("version") != 1 or manifest.get("profileIncluded") is not False:
        raise ValueError("Invalid clean package manifest")
    expected = set()
    for item in manifest["files"]:
        name = item["path"]
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name or relative.as_posix() != name:
            raise ValueError("Invalid manifest path")
        if name.casefold() in expected:
            raise ValueError("Duplicate manifest path")
        expected.add(name.casefold())
        path = ordinary_path(root / relative)
        if not path.is_file() or path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
            raise ValueError(f"Package hash mismatch: {name}")
    actual = {path.relative_to(root).as_posix().casefold() for path in checked_tree(root) if path != root / MANIFEST}
    if (root / "data").exists() or expected != actual:
        raise ValueError("Clean package inventory mismatch or user state present")
    return manifest


def archive(root, destination):
    root, destination = ordinary_path(root), ordinary_path(destination)
    if os.name == "nt" and destination.drive.upper() != "E:":
        raise ValueError("Archives must remain on E:")
    checksum = destination.with_suffix(destination.suffix + ".sha256")
    if destination.exists() or checksum.exists():
        raise FileExistsError(destination)
    if destination.is_relative_to(root):
        raise ValueError("Archive must be outside the package")
    manifest = verify(root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + f".{uuid.uuid4().hex}.partial")
    checksum_partial = partial.with_name(partial.name + ".sha256")
    expected = {item["path"]: item for item in manifest["files"]}
    manifest_payload = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    expected[MANIFEST] = {"bytes": len(manifest_payload), "sha256": hashlib.sha256(manifest_payload).hexdigest()}
    published_identity = None
    try:
        with zipfile.ZipFile(partial, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=4, allowZip64=True) as output:
            for name in sorted(expected):
                member = (PurePosixPath(root.name) / name).as_posix()
                if name == MANIFEST:
                    output.writestr(member, manifest_payload)
                else:
                    output.write(ordinary_path(root / name), member)
        with zipfile.ZipFile(partial) as output:
            if len(output.infolist()) != len(expected):
                raise ValueError("Archive member inventory mismatch")
            for name, item in expected.items():
                member = (PurePosixPath(root.name) / name).as_posix()
                if output.getinfo(member).file_size != item["bytes"]:
                    raise ValueError(f"Archive size mismatch: {name}")
                with output.open(member) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                        raise ValueError(f"Archive hash mismatch: {name}")
        if destination.exists() or checksum.exists():
            raise FileExistsError(destination)
        with checksum_partial.open("x", encoding="utf-8") as stream:
            stream.write(f"{digest(partial)}  {destination.name}\n")
        partial.rename(destination)
        published_identity = destination.stat().st_ino
        checksum_partial.rename(checksum)
        published_identity = None
    finally:
        if published_identity is not None and destination.exists() and destination.stat().st_ino == published_identity:
            destination.unlink()
        partial.unlink(missing_ok=True)
        checksum_partial.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description="Assemble a fresh, self-contained Windows x64 distribution")
    for argument in ("app", "worker", "models", "webview", "destination", "readme", "license-notes"):
        parser.add_argument("--" + argument, required=True, type=Path)
    parser.add_argument("--runtime-version", required=True)
    parser.add_argument("--worker-toc", required=True, type=Path)
    parser.add_argument("--webview-cab", required=True, type=Path)
    parser.add_argument("--webview-sha256", required=True)
    parser.add_argument("--zip", type=Path)
    arguments = vars(parser.parse_args())
    zipped = arguments.pop("zip")
    toc = ast.literal_eval(arguments.pop("worker_toc").read_text(encoding="utf-8"))[0]
    arguments["worker_inventory"] = {((PurePosixPath() if kind in {"EXECUTABLE", "PKG"} else PurePosixPath("_internal")) / name.replace("\\", "/")).as_posix()
                                     for name, source, kind in toc}
    arguments["webview_inventory"] = verified_webview_inventory(
        arguments.pop("webview_cab"), arguments.pop("webview_sha256"), arguments["runtime_version"]
    )
    result = assemble(**arguments)
    verify(arguments["destination"])
    if zipped is not None:
        archive(arguments["destination"], zipped)
    print(json.dumps({"files": len(result["files"]) + 1, "destination": str(arguments["destination"]), "zip": str(zipped) if zipped else None}))


if __name__ == "__main__":
    main()

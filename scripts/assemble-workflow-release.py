"""Build a clean offline payload from a fresh worker and previously verified runtime files."""

import argparse
import importlib.util
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--staging", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    staging = args.staging.resolve(strict=True)
    if staging.drive.upper() != "E:" or staging.name != "release-v0.1.35":
        raise ValueError("Expected the dedicated v0.1.35 release staging on E:")
    spec = importlib.util.spec_from_file_location("packager", root / "scripts/package-clean-portable.py")
    packager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    baseline = args.baseline.resolve(strict=True)
    stable = json.loads((baseline / packager.MANIFEST).read_text(encoding="utf-8"))
    webview_prefix = "resources/webview2/"
    webview_receipt = {
        item["path"][len(webview_prefix):]: item
        for item in stable["files"] if item["path"].startswith(webview_prefix)
    }
    models = args.models.resolve(strict=True)
    archived = json.loads((root / "distribution/manifest.json").read_text(encoding="utf-8"))
    model_receipt = {
        item["path"].removeprefix("resources/models/"): item
        for item in archived["files"] if item["path"].startswith("resources/models/")
    }
    for relative in packager.MODEL_FILES:
        packager.check_webview_payload(models / relative, model_receipt[relative])
    worker = staging / "worker-dist/sfx-worker"
    inventory = {file.relative_to(worker).as_posix() for file in packager.checked_tree(worker)}
    required = {
        "sfx-worker.exe", "sfx-worker.pkg", "_internal/sfx_model_kit/source_path_routes.sql",
        "_internal/gpu-libs/cublasLt64_12.dll", "_internal/gpu-libs/cudnn64_9.dll",
        "_internal/onnxruntime/capi/onnxruntime_providers_cuda.dll",
    }
    if not required <= inventory or any(name.startswith("_internal/torch/lib/") for name in inventory):
        raise ValueError(f"Unexpected GPU worker inventory: missing {required - inventory}")
    app = staging / "portable-shell.exe"
    if b"portable distribution is missing bundled" not in app.read_bytes():
        raise ValueError("Offline package needs portable-distribution")
    destination = staging / "payload"
    receipt = packager.assemble(
        app=app, worker=worker, models=models, webview=baseline / "resources/webview2",
        destination=destination, readme=root / "docs/release-v0.1.35.md",
        license_notes=root / "LICENSE_NOTES.md", runtime_version=stable["webview2Version"],
        worker_inventory=inventory, webview_inventory=webview_receipt,
    )
    receipt.update(build="workflow-v0.1.35", installerVersion="0.1.35",
                   nativeFeatures=["custom-protocol", "portable-distribution"], gpuIncluded=True)
    (destination / packager.MANIFEST).write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
    packager.verify(destination)
    print(json.dumps({"files": len(receipt["files"]), "bytes": sum(item["bytes"] for item in receipt["files"]),
                      "root": str(destination), "webview2": receipt["webview2Version"]}))


if __name__ == "__main__":
    main()

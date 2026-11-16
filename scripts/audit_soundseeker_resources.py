import hashlib
import json
import sys
import time
from pathlib import Path

import brotli


RESOURCES = (
    "/app-shell.html", "/index.html", "/css/layout.css", "/css/main.css", "/css/themes.css",
    "/js/layout.js", "/js/sidebar.js", "/js/search.js", "/js/detail.js",
    "/js/playback-engine.js", "/js/keyboard.js", "/js/state.js", "/js/layer.js",
    "/js/integration.js", "/js/effects-ui.js", "/js/ingest-progress.js",
    "/js/shell-audio-settings.js", "/js/layer_window_math.js", "/js/fx-quick.js",
    "/js/player.js", "/js/drag.js", "/js/splitter.js", "/js/state-core.js",
    "/js/virtual-table.js", "/js/search-core.js", "/js/shell-settings.js",
    "/js/endpoint-routes.js", "/js/tauri-config.js", "/js/table.js",
)


def decode_resource(data, start):
    decoder = brotli.Decompressor()
    output = []
    output_size = 0
    deadline = time.monotonic() + 20
    for offset in range(start, min(len(data), start + 8 * 1024 * 1024)):
        block = decoder.process(data[offset:offset + 1])
        if block:
            output_size += len(block)
            if output_size > 8 * 1024 * 1024:
                raise ValueError("Resource exceeds audit output bound")
            output.append(block)
        if decoder.is_finished():
            return b"".join(output), offset + 1 - start
        if offset % 4096 == 0 and time.monotonic() > deadline:
            raise TimeoutError("Resource audit decoding deadline")
    raise ValueError("Resource stream did not finish within bounds")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    project = Path(__file__).resolve().parents[1]
    destination = project / ".cache" / "reference-soundseeker-2026-09-08"
    destination.mkdir(parents=True, exist_ok=True)
    if destination.resolve() != project / ".cache" / "reference-soundseeker-2026-09-08":
        raise ValueError("Audit destination redirected outside its exact workspace path")
    source = Path(r"D:\soundseeker\SoundSeeker.exe")
    data = source.read_bytes()
    before = source.stat()
    manifest = {"source": str(source), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "purpose": "Read-only behavioral and layout audit; reference resources must not ship in the personal application", "resources": []}
    for resource in RESOURCES:
        needle = resource.encode("ascii")
        offset = data.find(needle)
        while offset >= 0:
            try:
                decoded, compressed_size = decode_resource(data, offset + len(needle))
                decoded.decode("utf-8")
                if resource == "/index.html" and b"<title>SoundSeeker</title>" not in decoded:
                    raise ValueError("Suffix matched a different module, not the SFX root page")
                if len(decoded) < 100:
                    raise ValueError("Not a complete UI resource")
                target = destination / resource.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(decoded)
                manifest["resources"].append({"uri": resource, "offset": offset, "compressedBytes": compressed_size,
                                              "bytes": len(decoded), "sha256": hashlib.sha256(decoded).hexdigest()})
                break
            except (brotli.error, ValueError, UnicodeDecodeError):
                offset = data.find(needle, offset + len(needle))
        else:
            manifest["resources"].append({"uri": resource, "error": "No validated embedded Brotli stream found"})
    after = source.stat()
    manifest["sourceUnchanged"] = before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns and hashlib.sha256(source.read_bytes()).hexdigest() == manifest["sha256"]
    if not manifest["sourceUnchanged"]:
        raise ValueError("Original package changed during audit")
    (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

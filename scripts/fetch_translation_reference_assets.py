import hashlib
import json
from pathlib import Path
import urllib.request


REVISION = "cf109095479db38d6df799875e34039d4938aaa6"
FILES = ("config.json", "generation_config.json", "tokenizer_config.json", "source.spm", "target.spm", "vocab.json")


def main():
    root = Path(__file__).resolve().parents[1] / ".cache" / "official-translation-reference-20260909"
    if root.drive.lower() != "e:":
        raise PermissionError("Reference assets must stay on E")
    root.mkdir(exist_ok=False)
    receipt = {"model": "Helsinki-NLP/opus-mt-zh-en", "revision": REVISION, "modelWeightsDownloaded": False, "files": {}}
    for name in FILES:
        url = f"https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/resolve/{REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=45) as response:
            content = response.read(10 * 1024 * 1024 + 1)
        if len(content) > 10 * 1024 * 1024:
            raise ValueError("Unexpected reference asset size")
        if name.endswith(".json"):
            json.loads(content)
        (root / name).write_bytes(content)
        receipt["files"][name] = {"url": url, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        print(name, len(content), flush=True)
    (root / "download-receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print("REFERENCE=" + str(root), flush=True)


if __name__ == "__main__":
    main()

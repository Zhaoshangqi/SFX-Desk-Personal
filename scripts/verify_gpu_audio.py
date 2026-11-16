import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

import numpy as np
import onnxruntime as ort

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
from sfx_model_kit.runtime import ClapRuntime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("backend", choices=["cpu", "cuda"])
    args = parser.parse_args()
    output = PROJECT / ".cache/gpu-audio-20260914"
    output.mkdir(exist_ok=True)
    engine = ClapRuntime(PROJECT / "models", providers=["CPUExecutionProvider"] if args.backend == "cpu" else None, intra_op_threads=2)
    engine.session_options.enable_profiling = True
    engine.session_options.profile_file_prefix = str(output / args.backend)
    timeline = np.arange(48000, dtype=np.float32) / 48000
    waveform = (0.15 * np.sin(2 * np.pi * 440 * timeline)).astype(np.float32)
    started = time.perf_counter()
    first = engine.embed_waveform(waveform, 48000)
    cold = time.perf_counter() - started
    actual = engine.audio_session.get_providers()
    if args.backend == "cuda":
        assert "CUDAExecutionProvider" in actual, actual
    timings = []
    for repeat in range(3):
        started = time.perf_counter()
        embedding = engine.embed_waveform(waveform, 48000)
        timings.append(time.perf_counter() - started)
        np.testing.assert_allclose(first, embedding, atol=1e-5, rtol=1e-4)
    text = engine.embed_text(["armor", "bow and arrow", "spider web shooting"])
    assert engine.text_session.get_providers() == ["CPUExecutionProvider"]
    profile = Path(engine.audio_session.end_profiling())
    events = json.loads(profile.read_text())
    providers = Counter(event.get("args", {}).get("provider") for event in events if event.get("cat") == "Node")
    if args.backend == "cuda":
        assert providers["CUDAExecutionProvider"] > 0, providers
    np.savez(output / (args.backend + ".npz"), audio=embedding, text=text)
    report = {"version": ort.__version__, "actualAudioProviders": actual,
              "actualTextProviders": engine.text_session.get_providers(), "coldSeconds": cold,
              "warmSeconds": timings, "profileProviders": dict(providers), "finite": bool(np.isfinite(embedding).all())}
    (output / (args.backend + ".json")).write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()

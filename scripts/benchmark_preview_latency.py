import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

import numpy as np
import soundfile as sf

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, now
from sfx_model_kit import preview_cancellation


def run(destination):
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "data").mkdir()
    initial = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/desktop_initial_schema.sql"
    with sqlite3.connect(destination / "data/app.sqlite3") as connection:
        connection.executescript(initial.read_text(encoding="utf-8"))
    service = DesktopService(destination / "data", destination / "no-models")
    results = []
    original_ffmpeg = preview_cancellation.run_ffmpeg
    decode_ms = []

    def measured_ffmpeg(command):
        started = time.perf_counter()
        try:
            return original_ffmpeg(command)
        finally:
            decode_ms.append((time.perf_counter() - started) * 1000)

    preview_cancellation.run_ffmpeg = measured_ffmpeg
    try:
        with connect(service.database) as connection:
            connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES(?,?,?,?,?)",
                               ("synthetic", "Synthetic preview benchmark", str(destination), now(), now()))
        for duration, rate, channels in [(12, 48000, 1), (60, 48000, 2), (90, 96000, 4)]:
            source = destination / f"synthetic-{duration}s-{rate}hz-{channels}ch.wav"
            block = np.random.default_rng(9).uniform(-.4, .4, (rate, channels)).astype("float32")
            with sf.SoundFile(source, "w", samplerate=rate, channels=channels, subtype="PCM_24") as audio:
                for second in range(duration):
                    audio.write(block)
            with source.open("rb") as stream:
                source_hash = hashlib.file_digest(stream, "sha256").hexdigest()
            stat = source.stat()
            with connect(service.database) as connection:
                file_id = connection.execute("INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                                             ("synthetic", str(source), source.name, source.stem, "wav", str(destination), stat.st_size, stat.st_mtime_ns, now())).lastrowid
            decode_ms.clear()
            started = time.perf_counter()
            cold = service.preview(file_id)
            cold_ms = (time.perf_counter() - started) * 1000
            cold_decode = list(decode_ms)
            warm_samples = []
            for repeat in range(5):
                started = time.perf_counter()
                assert service.preview(file_id) == cold
                warm_samples.append((time.perf_counter() - started) * 1000)
            with source.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == source_hash
            results.append({"durationSeconds": duration, "sampleRate": rate, "channels": channels,
                            "sourceBytes": stat.st_size, "coldMs": cold_ms, "ffmpegMs": cold_decode,
                            "warmMs": warm_samples, "warmDecodeCalls": len(decode_ms) - len(cold_decode),
                            "peakBins": len(cold["peaks"]), "sourceUnchanged": True})
        report = {"qa": str(destination), "syntheticAudioOnly": True, "nativeUiMeasured": False,
                  "audioListened": False, "samples": results}
        (destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
    finally:
        preview_cancellation.run_ffmpeg = original_ffmpeg
        service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (arguments.output or root / ".cache" / ("preview-latency-" + uuid.uuid4().hex)).resolve()
    if not output.is_relative_to(root / ".cache"):
        parser.error("Output must be a new directory inside the project .cache")
    run(output)

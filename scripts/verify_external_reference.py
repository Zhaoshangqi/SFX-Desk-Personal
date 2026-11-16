import json
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import digest
from sfx_model_kit.external_reference import validate_external_reference


def main():
    project = Path(__file__).resolve().parents[1]
    qa = project / ".cache" / ("external-reference-" + str(uuid.uuid4()))
    data = qa / "data"
    data.mkdir(parents=True)
    source = qa / "synthetic-twelve-seconds.wav"
    sample_positions = np.arange(12 * 48000, dtype=np.float64)
    waveform = np.sin(sample_positions * 2 * np.pi * 440 / 48000) * np.linspace(.05, .25, sample_positions.size)
    sf.write(source, waveform, 48000, subtype="PCM_16")
    before = digest(source)
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    service = DesktopService(data, project / "models")

    def wait_job(job):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            current = service.dispatch("external_reference_status", {"job_id": job["id"]})
            if current["state"] in {"completed", "failed", "cancelled"}:
                return current
            time.sleep(.05)
        raise TimeoutError("Synthetic reference verification timed out")

    try:
        started = time.perf_counter()
        pending = service.dispatch("start_external_reference", {"path": str(source)})
        submit_ms = (time.perf_counter() - started) * 1000
        foreground_started = time.perf_counter()
        ordinary = service.dispatch("search", {"query": "door", "mode": "keyword"})
        foreground_ms = (time.perf_counter() - foreground_started) * 1000
        concurrent_state = service.dispatch("external_reference_status", {"job_id": pending["id"]})["state"]
        completed = wait_job(pending)
        assert completed["state"] == "completed", completed
        descriptor = validate_external_reference(completed["reference"])
        assert descriptor["durationSeconds"] == 12 and completed["totalWindows"] == 2
        expected = service.reference_preparation._runtime.embed_audio(source)[0]
        actual = np.asarray(descriptor["embedding"], dtype=np.float32)
        assert np.allclose(actual, expected, rtol=0, atol=1e-7)
        with patch.object(service.reference_preparation, "_embed", side_effect=AssertionError("Identical reference should use prepared embedding cache")):
            repeated = wait_job(service.dispatch("start_external_reference", {"path": str(source)}))
        assert repeated["state"] == "completed" and repeated["reference"] == descriptor
        cancelled_job = service.dispatch("start_external_reference", {"path": str(source)})
        service.dispatch("cancel_external_reference", {"job_id": cancelled_job["id"]})
        cancelled = wait_job(cancelled_job)
        assert cancelled["state"] == "cancelled" and "reference" not in cancelled, cancelled
        assert digest(source) == before
        assert not list((data / "cache/reference-preparation").iterdir())
        assert ordinary["total"] == 0 and concurrent_state not in {"completed", "failed", "cancelled"}
        report = {"qaRoot": str(qa), "submitMs": submit_ms, "keywordDuringPreparationMs": foreground_ms, "stateAfterKeyword": concurrent_state,
                  "reference": descriptor, "windows": completed["totalWindows"], "arrayExact": bool(np.array_equal(actual, expected)), "maximumEmbeddingDifference": float(np.max(np.abs(actual - expected))),
                  "sameSourceUsedCache": True, "cancelledState": cancelled["state"], "sourceUnchanged": True, "temporaryFilesCleaned": True,
                  "scope": "Synthetic 12s/48kHz/mono PCM16 only. FFmpeg decode compared with existing SoundFile window aggregation on this fixture; no multichannel/resampler equivalence claim. Empty-catalog keyword RPC proves dispatch stays available, not real-scale concurrent search p95.",
                  "desktopControlled": False, "dawTested": False}
        output = project / "reports" / f"external-reference-{datetime.now():%Y-%m-%d-%H%M%S}.json"
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(output)
        print(json.dumps({key: value for key, value in report.items() if key != "reference"}))
    finally:
        service.close()


if __name__ == "__main__":
    main()

import hashlib
import json
import os
from pathlib import Path
import statistics
import threading
import time
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import desktop_service


@pytest.mark.skipif(os.environ.get("SFX_REGION_TIMINGS") != "1", reason="Opt-in controlled synthetic backend timings")
def test_synthetic_old_prepare_clip_vs_loaded_region(tmp_path):
    assert tmp_path.drive.upper() == "E:"
    service = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    service.data_root = tmp_path / "synthetic-profile"
    service.preview_lock = threading.Lock()
    source = tmp_path / "synthetic-12s-96khz-4ch.wav"
    block = np.random.default_rng(17).uniform(-0.3, 0.3, (96000, 4)).astype("float32")
    with sf.SoundFile(source, "w", samplerate=96000, channels=4, subtype="FLOAT") as output:
        for second in range(12):
            output.write(block)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    service.file_path = lambda file_id: source
    loaded = service.preview(1)
    params = {"file_id": 1, "start": 3.125, "end": 5.75, "source_identity": loaded["sourceIdentity"]}
    old_ms, cold_ms, hit_ms = [], [], []
    for repeat in range(7):
        started = time.perf_counter_ns()
        old = service.prepare_clip(**params)
        old_ms.append((time.perf_counter_ns() - started) / 1e6)
        export_files = {path for path in service.data_root.rglob("*") if path.is_file() and "exports" in path.parts}
        with patch.object(service, "file_path", side_effect=AssertionError("Region must not resolve original")), \
                patch.object(desktop_service, "resolve_ffmpeg", side_effect=AssertionError("Region must not resolve FFmpeg")):
            started = time.perf_counter_ns()
            region = service.preview(phase="region", **params)
            cold_ms.append((time.perf_counter_ns() - started) / 1e6)
            started = time.perf_counter_ns()
            assert service.preview(phase="region", **params) == region
            hit_ms.append((time.perf_counter_ns() - started) / 1e6)
        assert region["duration"] == old["duration"] == 2.625
        assert export_files == {path for path in service.data_root.rglob("*") if path.is_file() and "exports" in path.parts}
        cached = Path(region["previewPath"])
        assert cached.is_relative_to(tmp_path)
        cached.unlink()
        cached.with_suffix(".json").unlink()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    result = {"syntheticOnly": True, "nativeUiMeasured": False, "playbackMeasured": False,
              "networkMeasured": False, "frontend300msDelayIncluded": False,
              "osCacheCold": False, "proxyAlreadyLoaded": True, "trials": 7,
              "source": {"seconds": 12, "sampleRate": 96000, "channels": 4, "subtype": "FLOAT"},
              "selectionSeconds": 2.625, "outputPcmBytes": 126000 * 4,
              "milliseconds": {"oldPrepareClip": old_ms, "regionCacheMiss": cold_ms, "regionCacheHit": hit_ms},
              "medianMilliseconds": {"oldPrepareClip": statistics.median(old_ms),
                                     "regionCacheMiss": statistics.median(cold_ms),
                                     "regionCacheHit": statistics.median(hit_ms)}}
    print("REGION_TIMING " + json.dumps(result))

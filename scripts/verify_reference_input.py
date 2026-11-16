import base64
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from sfx_model_kit.desktop_store import digest


def verify_reference_input(request, qa):
    source = qa / "reference-input-stereo.wav"
    positions = np.arange(3 * 48000)
    samples = np.column_stack((np.sin(positions * 2 * np.pi * 440 / 48000) * .15,
                               np.sin(positions * 2 * np.pi * 880 / 48000) * .1))
    sf.write(source, samples, 48000, subtype="PCM_16")
    before = digest(source)
    upload_started = time.perf_counter()
    upload = request("begin_reference_upload", {"file_name": "参考立体声.wav", "size": source.stat().st_size})
    token = upload["token"]
    assert upload["chunkBytes"] == 196608
    offset = 0
    chunks = 0
    with source.open("rb") as stream:
        while block := stream.read(upload["chunkBytes"]):
            params = {"token": token, "offset": offset, "data": base64.b64encode(block).decode("ascii")}
            acknowledgement = request("append_reference_upload", params)
            offset += len(block)
            assert acknowledgement["offset"] == offset
            if chunks == 0:
                assert request("append_reference_upload", params)["offset"] == offset
            chunks += 1
    assert chunks >= 2
    sealed = request("seal_reference_upload", {"token": token})
    assert sealed["sha256"] == before
    assert request("seal_reference_upload", {"token": token}) == sealed
    upload_seconds = time.perf_counter() - upload_started
    preparation_started = time.perf_counter()
    started = request("start_reference_upload", {"token": token})
    assert request("start_reference_upload", {"token": token})["id"] == started["id"]
    concurrent_keyword = request("search", {"query": "tone", "mode": "keyword"})
    deadline = time.monotonic() + 180
    completed = started
    while completed["state"] not in {"completed", "failed", "cancelled"} and time.monotonic() < deadline:
        time.sleep(.05)
        completed = request("external_reference_status", {"job_id": started["id"]})
    assert completed["state"] == "completed", completed
    preparation_seconds = time.perf_counter() - preparation_started
    reference = completed["reference"]
    assert reference["sha256"] == before and reference["fileName"] == "参考立体声.wav"
    assert reference["durationSeconds"] == 3
    token_cancel = {"scope": "reference_preview", "generation": 1}
    cancelled = request("cancel_request", token_cancel)
    assert cancelled["status"] == "not_found"
    request("preview_external_reference", {"job_id": started["id"]},
            scheduling=token_cancel, expected_error="RequestCancelled")
    preview_started = time.perf_counter()
    preview = request("preview_external_reference", {"job_id": started["id"]},
                      scheduling={"scope": "reference_preview", "generation": 2})
    preview_seconds = time.perf_counter() - preview_started
    assert preview["jobId"] == started["id"] and preview["sourceSha256"] == before
    assert preview["frames"] == 144000 and preview["channels"] == 2 and preview["sampleRate"] == 48000
    assert preview["durationSeconds"] == 3 and 0 < len(preview["peaks"]) <= 600
    decoded, rate = sf.read(preview["path"], dtype="int16", always_2d=True)
    expected, source_rate = sf.read(source, dtype="int16", always_2d=True)
    assert rate == source_rate == 48000 and np.array_equal(decoded, expected)
    assert request("external_reference_status", {"job_id": started["id"]}) == completed
    released = request("release_reference_upload", {"token": token})
    assert released["released"] and not released["pending"] and released["jobId"] == started["id"]
    assert not Path(sealed["path"]).exists()
    cache_started = time.perf_counter()
    cached = request("preview_external_reference", {"job_id": started["id"]},
                     scheduling={"scope": "reference_preview", "generation": 3})
    cache_seconds = time.perf_counter() - cache_started
    assert cached == preview
    search = request("search", {"mode": "audio", "external_reference": reference})
    assert not search["warning"]
    assert before == digest(source)
    return {"uploadChunks": chunks, "uploadedBytes": offset, "seal": sealed,
            "timingsSeconds": {"uploadAndSeal": upload_seconds, "prepare": preparation_seconds,
                               "preview": preview_seconds, "previewCache": cache_seconds},
            "job": completed, "preview": preview, "release": released,
            "sourceSha256": before, "previewSha256": digest(Path(preview["path"])),
            "previewStereoSamplesExact": True, "cacheAfterStagingReleaseExact": True,
            "duplicateAppendSealStartSafe": True, "keywordDuringPreparation": concurrent_keyword,
            "externalSearchAfterRelease": search, "sourceUnchanged": True,
            "desktopControlled": False, "actualOsDropTested": False, "actualPlaybackTested": False}

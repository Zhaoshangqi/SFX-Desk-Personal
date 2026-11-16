import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import numpy as np
import soundfile as sf

from .audio_clips import BLOCK_FRAMES, MAX_SELECTION_SECONDS, _bounds, _seconds
from .preview_staging import is_network_source
from .request_context import RequestCancelled, checkpoint, commit
from . import waveform_preview


SAMPLE_RATE = 48000
CHANNELS = 2
MAX_RECEIPT_BYTES = 16384
CACHE_VERSION = 2
FADE_FRAMES = round(SAMPLE_RATE * 0.005)


def _declick(block, offset, frames):
    fade_frames = min(FADE_FRAMES, (frames + 1) // 2)
    if offset >= fade_frames and offset + len(block) <= frames - fade_frames:
        return
    positions = np.arange(offset, offset + len(block))
    distance = np.minimum(positions, frames - 1 - positions)
    edges = distance < fade_frames
    gain = distance[edges] / max(1, fade_frames - 1)
    block[edges] = np.rint(block[edges] * gain[:, None]).astype(np.int16)


def _owned_path(root, path):
    if is_network_source(path) or not path.is_relative_to(root):
        raise ValueError("Region preview requires an owned local cache")
    current = path
    while current != root:
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError("Region preview cache cannot use filesystem links")
        current = current.parent
    return path


def _stamp(stat):
    return {"bytes": stat.st_size, "modifiedNs": stat.st_mtime_ns}


def _snapshot(directory, identity, file_id):
    proxy = directory / (identity + ".v3.wav")
    before = _stamp(proxy.stat())
    result = waveform_preview.read_complete_preview(directory, identity, file_id)
    if result is None or type(result["fileId"]) is not int or before != _stamp(proxy.stat()):
        raise ValueError("Missing or invalid complete preview snapshot; reload the preview")
    return result, {"path": str(proxy), **before}


def _validate_audio(audio, frames=None):
    if (audio.format not in {"WAV", "WAVEX"} or audio.subtype != "PCM_16"
            or audio.samplerate != SAMPLE_RATE or audio.channels != CHANNELS or audio.frames <= 0
            or (frames is not None and audio.frames != frames)):
        raise ValueError("Region preview requires complete stereo 48 kHz PCM16 WAV frames")


def _validate_hit(destination, receipt, result, revision):
    if not receipt.is_file() or receipt.stat().st_size > MAX_RECEIPT_BYTES:
        raise ValueError("Invalid region preview cache receipt")
    payload = json.loads(receipt.read_text(encoding="utf8"))
    if (not isinstance(payload, dict) or payload.get("version") != CACHE_VERSION
            or payload.get("result") != result or payload.get("proxy") != revision
            or {key: payload.get(key) for key in ("bytes", "modifiedNs")} != _stamp(destination.stat())
            or destination.stat().st_size != 44 + (result["endFrame"] - result["startFrame"]) * 4):
        raise ValueError("Invalid or stale region preview cache; retry the selection")
    with sf.SoundFile(destination) as audio:
        _validate_audio(audio, result["endFrame"] - result["startFrame"])


def region_preview(service, file_id, start, end, source_identity):
    """Audition the loaded local proxy snapshot, not the current original source.

    Seconds round to nearest 48 kHz frame (ties to even), end exclusive.
    Only audition endpoints receive a symmetric, duration-adapted 5 ms fade.
    Interior PCM16 samples and the selected frame count remain unchanged.
    Cache entries are disposable and never create an AudioClips export artifact.
    """
    checkpoint()
    if type(file_id) is not int or file_id <= 0:
        raise ValueError("file_id must be a positive integer")
    if not isinstance(source_identity, str) or re.fullmatch("[0-9a-f]{64}", source_identity) is None:
        raise ValueError("Region preview requires the loaded source identity")
    start, end = _seconds(start, "start"), _seconds(end, "end")
    if end <= start or end - start > MAX_SELECTION_SECONDS:
        raise ValueError("Invalid region range or selection exceeds the duration limit")
    start_frame, end_frame = _bounds(start, end, SAMPLE_RATE, CHANNELS)
    root = Path(service.data_root).absolute()
    if is_network_source(root) or is_network_source(root.resolve()):
        raise ValueError("Region preview requires a local data root")
    directory = _owned_path(root, root / "cache/previews")
    proxy = _owned_path(root, directory / (source_identity + ".v3.wav"))
    _owned_path(root, proxy.with_suffix(".json"))
    namespace = os.path.normcase(os.path.abspath(directory))
    cache_identity = hashlib.sha256(f"{namespace}\0{source_identity}".encode("utf8")).hexdigest()
    key = f"region-v{CACHE_VERSION}-{cache_identity}-{start_frame}-{end_frame}"
    destination = _owned_path(root, directory / (key + ".wav"))
    receipt = _owned_path(root, destination.with_suffix(".json"))
    result = {"previewPath": str(destination), "duration": (end_frame - start_frame) / SAMPLE_RATE,
              "sourceIdentity": source_identity, "fileId": file_id, "startFrame": start_frame,
              "endFrame": end_frame, "sampleRate": SAMPLE_RATE, "channels": CHANNELS}
    temporary = directory / (key + "." + uuid.uuid4().hex + ".partial.wav")
    temporary_receipt = temporary.with_suffix(".json")
    owned = []
    try:
        snapshot, revision = _snapshot(directory, source_identity, file_id)
        checkpoint()
        with proxy.open("rb") as stream, sf.SoundFile(stream) as audio:
            if _stamp(os.fstat(stream.fileno())) != {key: revision[key] for key in ("bytes", "modifiedNs")}:
                raise ValueError("Preview snapshot changed before audition")
            _validate_audio(audio)
            if abs(audio.frames / SAMPLE_RATE - snapshot["duration"]) > 1 / SAMPLE_RATE + 1e-9:
                raise ValueError("Complete preview duration does not match its snapshot")
            if end > snapshot["duration"] or end_frame > audio.frames:
                raise ValueError("Region range exceeds the loaded preview duration")
            if destination.exists() or receipt.exists():
                _validate_hit(destination, receipt, result, revision)
                if _snapshot(directory, source_identity, file_id) != (snapshot, revision):
                    raise ValueError("Preview snapshot changed during audition")
                checkpoint()
                commit()
                return result
            checkpoint()
            audio.seek(start_frame)
            frames = end_frame - start_frame
            remaining = frames
            with temporary.open("xb") as output_stream:
                owned.append(temporary)
                with sf.SoundFile(output_stream, mode="w", samplerate=SAMPLE_RATE, channels=CHANNELS,
                                  format="WAV", subtype="PCM_16") as output:
                    while remaining:
                        checkpoint()
                        count = min(BLOCK_FRAMES, remaining)
                        block = audio.read(count, dtype="int16", always_2d=True)
                        checkpoint()
                        if len(block) != count:
                            raise ValueError("Preview ended before the selected region")
                        _declick(block, frames - remaining, frames)
                        output.write(block)
                        remaining -= count
        checkpoint()
        with sf.SoundFile(temporary) as audio:
            _validate_audio(audio, end_frame - start_frame)
        payload = {"version": CACHE_VERSION, "result": result, "proxy": revision, **_stamp(temporary.stat())}
        with temporary_receipt.open("x", encoding="utf8") as output:
            owned.append(temporary_receipt)
            json.dump(payload, output, allow_nan=False)
        if _snapshot(directory, source_identity, file_id) != (snapshot, revision):
            raise ValueError("Preview snapshot changed during audition")
        checkpoint()
        commit()
        temporary.replace(destination)
        temporary_receipt.replace(receipt)
        return result
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, RequestCancelled):
            raise
        destination.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)
        raise ValueError("Invalid region preview: " + str(error)) from error
    finally:
        for path in owned:
            path.unlink(missing_ok=True)

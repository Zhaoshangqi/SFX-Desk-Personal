import hashlib
import json
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import uuid

import numpy as np
import soundfile as sf

from .active_audio_ranges import detect_active_audio_ranges
from .audio_clips import MAX_SELECTION_SECONDS, _bounds, _seconds, iter_range_blocks
from .preview_staging import is_network_source
from .request_context import RequestCancelled, checkpoint, commit
from . import waveform_preview


SAMPLE_RATE = 48000
CHANNELS = 2
MAX_RECEIPT_BYTES = 16384
CACHE_VERSION = 2
TRANSFORM_CACHE_VERSION = 3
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


def _validate_hit(destination, receipt, result, revision, version, transform):
    if not receipt.is_file() or receipt.stat().st_size > MAX_RECEIPT_BYTES:
        raise ValueError("Invalid region preview cache receipt")
    payload = json.loads(receipt.read_text(encoding="utf8"))
    stamp = _stamp(destination.stat())
    if (not isinstance(payload, dict) or payload.get("version") != version
            or payload.get("result") != result or payload.get("proxy") != revision
            or payload.get("transform") != transform
            or any(payload.get(key) != value for key, value in stamp.items())
            or stamp["bytes"] != 44 + (result["endFrame"] - result["startFrame"]) * 4):
        raise ValueError("Invalid or stale region preview cache; retry the selection")
    with sf.SoundFile(destination) as audio:
        _validate_audio(audio, result["endFrame"] - result["startFrame"])
    return stamp


def _write_pcm16(output_stream, blocks, frames, channel=None):
    offset = 0
    with sf.SoundFile(output_stream, mode="w", samplerate=SAMPLE_RATE, channels=CHANNELS,
                      format="WAV", subtype="PCM_16") as output:
        for block in blocks:
            if block.dtype == np.float32:
                # Clamp before quantizing; pitch DSP can overshoot full scale.
                np.clip(block, -1, 32767 / 32768, out=block)
                block = np.rint(block * 32768).astype(np.int16)
            if block.shape[1] == 1:
                block = np.repeat(block, CHANNELS, axis=1)
            elif channel is not None:
                block[:, 1 - channel] = block[:, channel]
            _declick(block, offset, frames)
            output.write(block)
            offset += len(block)


def _render_pitch(output_stream, audio, start, end, reverse, channel, semitones, directory):
    from . import pitch_shift

    frames, channels = end - start, CHANNELS if channel is None else 1
    if frames * 10 < SAMPLE_RATE:
        raise ValueError("Nonzero pitch shift requires at least 100 ms of audio")
    if frames * channels * 4 + pitch_shift._WAV_HEADER_ALLOWANCE > pitch_shift._MAX_FILE_BYTES:
        raise ValueError("Pitch shift source exceeds the WAV byte limit")
    with TemporaryDirectory(prefix=".region-dsp-", dir=directory) as scratch:
        source = Path(scratch) / "crop.wav"
        shifted = Path(scratch) / "shift.wav"
        with sf.SoundFile(source, mode="w", samplerate=SAMPLE_RATE, channels=channels,
                          format="WAV", subtype="FLOAT") as staged:
            for block in iter_range_blocks(audio, start, end, reverse=reverse):
                staged.write(block if channel is None else block[:, channel:channel + 1])
        pitch_shift.pitch_shift_wav(source, shifted, semitones)
        with sf.SoundFile(shifted) as rendered:
            if (rendered.format not in {"WAV", "WAVEX"} or rendered.subtype != "FLOAT"
                    or (rendered.frames, rendered.samplerate, rendered.channels) != (frames, SAMPLE_RATE, channels)):
                raise ValueError("Pitch shift did not preserve the selected WAV frames")
            _write_pcm16(output_stream, iter_range_blocks(rendered, 0, frames), frames)


def _with_activity(result, path, threshold):
    if threshold is None:
        return result
    ranges = detect_active_audio_ranges(path, threshold_dbfs=threshold)
    return {**result, "activeRanges": [list(pair) for pair in ranges]}


def region_preview(service, file_id, start, end, source_identity, reverse=False, *,
                   pitch_semitones=0, channel="all", active_threshold_dbfs=None):
    """Audition the loaded local proxy snapshot, not the current original source.

    Seconds round to nearest 48 kHz frame (ties to even), end exclusive.
    The displayed source end may snap back to the end of a validated proxy.
    Only audition endpoints receive a symmetric, duration-adapted 5 ms fade.
    The selected frame count is unchanged; untransformed interior PCM16 samples
    are copied exactly. Opt-in activity uses local seconds in final WAV order.
    Cache entries are disposable and never create an AudioClips export artifact.
    """
    checkpoint()
    if type(file_id) is not int or file_id <= 0:
        raise ValueError("file_id must be a positive integer")
    if not isinstance(source_identity, str) or re.fullmatch("[0-9a-f]{64}", source_identity) is None:
        raise ValueError("Region preview requires the loaded source identity")
    if type(reverse) is not bool:
        raise ValueError("Reverse must be a boolean")
    if type(pitch_semitones) not in (int, float) or not -12 <= pitch_semitones <= 12:
        raise ValueError("Pitch semitones must be a finite number in [-12, 12]")
    if channel not in ("all", "left", "right"):
        raise ValueError("Region channel must be all, left, or right")
    if active_threshold_dbfs is not None and (type(active_threshold_dbfs) not in (int, float)
                                               or not -math.inf < active_threshold_dbfs <= 0):
        raise ValueError("Active threshold must be a finite dBFS value at or below zero")
    pitch_semitones = float(pitch_semitones) or 0.0
    channel_index = {"all": None, "left": 0, "right": 1}[channel]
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
    transform = None
    version = CACHE_VERSION
    key_material = f"{namespace}\0{source_identity}"
    if pitch_semitones or channel_index is not None:
        version = TRANSFORM_CACHE_VERSION
        transform = {"pitchSemitones": pitch_semitones, "channel": channel, "reverse": reverse}
        key_material += "\0" + json.dumps(transform, sort_keys=True, separators=(",", ":"))
    cache_identity = hashlib.sha256(key_material.encode("utf8")).hexdigest()
    def cache_paths(last_frame):
        suffix = "-reverse" if reverse else ""
        key = f"region-v{version}-{cache_identity}-{start_frame}-{last_frame}{suffix}"
        wav = _owned_path(root, directory / (key + ".wav"))
        return wav, _owned_path(root, wav.with_suffix(".json"))

    destination, receipt = cache_paths(end_frame)
    temporary = directory / (".region-" + uuid.uuid4().hex + ".partial.wav")
    temporary_receipt = temporary.with_suffix(".json")
    owned = []
    keep_cache = False
    try:
        snapshot, revision = _snapshot(directory, source_identity, file_id)
        if channel_index is not None and snapshot["channels"] != 2:
            raise ValueError("Left/right region audition requires exactly two original channels")
        checkpoint()
        with proxy.open("rb") as stream, sf.SoundFile(stream) as audio:
            if _stamp(os.fstat(stream.fileno())) != {key: revision[key] for key in ("bytes", "modifiedNs")}:
                raise ValueError("Preview snapshot changed before audition")
            _validate_audio(audio)
            snapshot_end = snapshot["duration"]
            if abs(audio.frames / SAMPLE_RATE - snapshot_end) > 1 / SAMPLE_RATE + 1e-9:
                raise ValueError("Complete preview duration does not match its snapshot")
            # JSON round trips can shift the exact source endpoint by a few ULPs.
            at_source_end = abs(end - snapshot_end) <= 4 * math.ulp(snapshot_end)
            if at_source_end and end_frame > audio.frames > start_frame:
                end_frame = audio.frames
                destination, receipt = cache_paths(end_frame)
            if (end > snapshot_end and not at_source_end) or end_frame > audio.frames:
                raise ValueError("Region range exceeds the loaded preview duration")
            result = {"previewPath": str(destination), "duration": (end_frame - start_frame) / SAMPLE_RATE,
                      "sourceIdentity": source_identity, "fileId": file_id, "startFrame": start_frame,
                      "endFrame": end_frame, "sampleRate": SAMPLE_RATE, "channels": CHANNELS}
            if reverse:
                result["reversed"] = True
            if destination.exists() or receipt.exists():
                stamp = _validate_hit(destination, receipt, result, revision, version, transform)
                # Analysis errors do not invalidate an otherwise playable cache hit.
                keep_cache = True
                response = _with_activity(result, destination, active_threshold_dbfs)
                keep_cache = False
                if _stamp(destination.stat()) != stamp:
                    raise ValueError("Region preview changed during audition")
                if _snapshot(directory, source_identity, file_id) != (snapshot, revision):
                    raise ValueError("Preview snapshot changed during audition")
                checkpoint()
                commit()
                return response
            checkpoint()
            frames = end_frame - start_frame
            with temporary.open("xb") as output_stream:
                owned.append(temporary)
                if pitch_semitones:
                    _render_pitch(output_stream, audio, start_frame, end_frame, reverse, channel_index,
                                  pitch_semitones, directory)
                else:
                    blocks = iter_range_blocks(audio, start_frame, end_frame, reverse=reverse, dtype="int16")
                    _write_pcm16(output_stream, blocks, frames, channel_index)
        checkpoint()
        with sf.SoundFile(temporary) as audio:
            _validate_audio(audio, end_frame - start_frame)
        response = _with_activity(result, temporary, active_threshold_dbfs)
        payload = {"version": version, "result": result, "proxy": revision, **_stamp(temporary.stat())}
        if transform is not None:
            payload["transform"] = transform
        with temporary_receipt.open("x", encoding="utf8") as output:
            owned.append(temporary_receipt)
            json.dump(payload, output, allow_nan=False)
        if _snapshot(directory, source_identity, file_id) != (snapshot, revision):
            raise ValueError("Preview snapshot changed during audition")
        checkpoint()
        commit()
        temporary.replace(destination)
        temporary_receipt.replace(receipt)
        return response
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, RequestCancelled):
            raise
        if not keep_cache:
            destination.unlink(missing_ok=True)
            receipt.unlink(missing_ok=True)
        raise ValueError("Invalid region preview: " + str(error)) from error
    finally:
        for path in owned:
            path.unlink(missing_ok=True)

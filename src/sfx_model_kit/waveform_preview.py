import json
import uuid

import numpy as np
import soundfile as sf

from .audio_clips import source_identity
from .request_context import checkpoint, commit


MAX_METADATA_BYTES = 16 * 1024 * 1024
READ_BLOCK_FRAMES = 65536
READ_BLOCK_BYTES = 1024 * 1024


def valid_waveform(result, identity, file_id):
    try:
        peaks = result["peaks"]
        channels = result["channelPeaks"]
        return (result["fileId"] == file_id and result["sourceIdentity"] == identity
                and type(result["duration"]) in (int, float) and 0 < result["duration"] < float("inf")
                and type(result["sampleRate"]) is int and result["sampleRate"] > 0
                and type(result["channels"]) is int and result["channels"] > 0
                and isinstance(peaks, list) and 1 <= len(peaks) <= 600
                and isinstance(channels, list) and len(channels) == result["channels"]
                and all(type(peak) in (int, float) and 0 <= peak < float("inf") for peak in peaks)
                and all(isinstance(channel, list) and len(channel) == len(peaks)
                        and all(type(peak) in (int, float) and 0 <= peak < float("inf") for peak in channel)
                        for channel in channels))
    except (KeyError, TypeError, ValueError):
        return False


def read_complete_preview(directory, identity, file_id):
    destination = directory / (identity + ".v3.wav")
    metadata = directory / (identity + ".v3.json")
    try:
        if not destination.is_file() or not metadata.is_file() or metadata.stat().st_size > MAX_METADATA_BYTES:
            return None
        cached = json.loads(metadata.read_text(encoding="utf8"))
        result = cached["result"]
        stat = destination.stat()
        if (cached["version"] == 3 and valid_waveform(result, identity, file_id)
                and result["path"] == str(destination)
                and cached["bytes"] == stat.st_size and cached["modifiedNs"] == stat.st_mtime_ns):
            return result
    except (KeyError, TypeError, ValueError, OSError):
        pass
    return None


def read_waveform(directory, identity, file_id):
    metadata = directory / (identity + ".wave-v1.json")
    try:
        if not metadata.is_file() or metadata.stat().st_size > MAX_METADATA_BYTES:
            return None
        cached = json.loads(metadata.read_text(encoding="utf8"))
        result = cached["result"]
        if cached["version"] == 1 and result["path"] == "" and valid_waveform(result, identity, file_id):
            return result
    except (KeyError, TypeError, ValueError, OSError):
        pass
    return None


def extract_waveform(audio):
    frames, sample_rate, channels = audio.frames, audio.samplerate, audio.channels
    if frames <= 0 or sample_rate <= 0 or channels <= 0:
        raise ValueError("Empty preview")
    bin_size = max(1, (frames + 599) // 600)
    read_size = min(READ_BLOCK_FRAMES, READ_BLOCK_BYTES // (channels * 4))
    if read_size < 1:
        raise ValueError("Audio frame exceeds waveform read limit")
    channel_peaks = []
    maxima = np.zeros(channels, dtype=np.float32)
    bin_frames = 0
    blocks = iter(audio.blocks(blocksize=read_size, dtype="float32", always_2d=True))
    while True:
        checkpoint()
        try:
            block = next(blocks)
        except StopIteration:
            break
        checkpoint()
        offset = 0
        while offset < len(block):
            count = min(bin_size - bin_frames, len(block) - offset)
            np.maximum(maxima, np.max(np.abs(block[offset:offset + count]), axis=0), out=maxima)
            offset += count
            bin_frames += count
            if bin_frames == bin_size:
                channel_peaks.append(maxima.copy())
                maxima.fill(0)
                bin_frames = 0
    if bin_frames:
        channel_peaks.append(maxima.copy())
    if not channel_peaks:
        raise ValueError("Empty preview")
    values = np.asarray(channel_peaks, dtype=np.float32)
    return {"duration": frames / sample_rate, "sampleRate": sample_rate, "channels": channels,
            "peaks": np.max(values, axis=1).tolist(), "channelPeaks": values.T.tolist()}


def waveform_preview(service, file_id, expected_identity=None, *, allow_fallback=True):
    checkpoint()
    source = service.file_path(file_id)
    identity = source_identity(source)
    if expected_identity is not None and identity != expected_identity:
        raise ValueError("Source changed since waveform; refresh the preview")
    directory = service.data_root / "cache/previews"
    directory.mkdir(parents=True, exist_ok=True)
    result = read_complete_preview(directory, identity, file_id) or read_waveform(directory, identity, file_id)
    if result is not None:
        if source_identity(source) != identity:
            raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
        checkpoint()
        commit()
        return result
    checkpoint()
    try:
        audio = sf.SoundFile(source)
    except RuntimeError as error:
        if not allow_fallback:
            raise ValueError("Unsupported source codec for waveform thumbnail") from error
        return service._preview(file_id, expected_identity=identity)
    with audio:
        result = {"path": "", "fileId": file_id, "sourceIdentity": identity, **extract_waveform(audio)}
    if not valid_waveform(result, identity, file_id):
        raise ValueError("Invalid source waveform")
    destination = directory / (identity + ".wave-v1.json")
    temporary = directory / (identity + "." + uuid.uuid4().hex + ".wave.partial.json")
    created = False
    try:
        payload = json.dumps({"version": 1, "result": result}, allow_nan=False).encode("utf8")
        if len(payload) > MAX_METADATA_BYTES:
            raise ValueError("Waveform metadata exceeds its size limit")
        with temporary.open("xb") as stream:
            created = True
            stream.write(payload)
        if source_identity(source) != identity:
            raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
        checkpoint()
        commit()
        try:
            temporary.replace(destination)
        except PermissionError:
            if read_waveform(directory, identity, file_id) is None:
                raise
    finally:
        if created:
            temporary.unlink(missing_ok=True)
    return result

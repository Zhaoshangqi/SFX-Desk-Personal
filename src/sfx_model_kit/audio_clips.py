from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf

from .audio import resolve_ffmpeg
from .request_context import checkpoint


MAX_SELECTION_SECONDS = 30 * 60
MAX_OUTPUT_BYTES = 2 * 1024**3
MAX_CHANNELS = 64
MAX_SAMPLE_RATE = 768000
BLOCK_FRAMES = 65536
WAV_HEADER_ALLOWANCE = 4096
PROBE_TIMEOUT_SECONDS = 30
DECODE_TIMEOUT_SECONDS = 180


def source_identity(path: str | Path) -> str:
    """Fingerprint resolved source path, byte size and nanosecond modification time."""
    resolved = Path(path).resolve(strict=True)
    stat = resolved.stat()
    return hashlib.sha256(f"{resolved}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()


def _check_source(service, file_id, source, expected):
    current = Path(service.file_path(file_id))
    if current.resolve(strict=True) != source or source_identity(current) != expected:
        raise ValueError("Source changed since preview; refresh the source identity")


def _seconds(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number of seconds")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite") from error
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return result


def _bounds(start, end, sample_rate, channels):
    if not 0 < sample_rate <= MAX_SAMPLE_RATE or not 0 < channels <= MAX_CHANNELS:
        raise ValueError("Source sample rate or channel count exceeds the resource limit")
    start_frame, end_frame = round(start * sample_rate), round(end * sample_rate)
    frames = end_frame - start_frame
    if frames <= 0:
        raise ValueError("Selection must contain at least one sample frame")
    if end_frame > 2**63 - 1 or frames / sample_rate > MAX_SELECTION_SECONDS:
        raise ValueError("Selection exceeds the duration limit")
    if frames * channels * 4 + WAV_HEADER_ALLOWANCE > MAX_OUTPUT_BYTES:
        raise ValueError("Selection exceeds the output byte limit")
    return start_frame, end_frame


def _safe_file_name(source, reverse=False):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source.stem).strip(" .")[:80].rstrip(" .")
    stem = stem or "audio"
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem):
        stem = "_" + stem
    return stem + ("__reverse.wav" if reverse else "__clip.wav")


def iter_range_blocks(audio, start, end, *, reverse=False, dtype="float32"):
    if not reverse:
        audio.seek(start)
    remaining = end - start
    while remaining:
        checkpoint()
        count = min(BLOCK_FRAMES, remaining)
        if reverse:
            audio.seek(start + remaining - count)
        block = audio.read(count, dtype=dtype, always_2d=True)
        checkpoint()
        if len(block) != count:
            raise ValueError("Source ended before the selection was decoded")
        yield block[::-1].copy() if reverse else block
        remaining -= count


def _allocate_directory(data_root):
    data_root = Path(data_root).resolve()
    root = data_root / "exports" / "clips"
    if not root.resolve().is_relative_to(data_root):
        raise ValueError("Clip directory escapes the owned data root")
    root.mkdir(parents=True, exist_ok=True)
    if not root.resolve().is_relative_to(data_root):
        raise ValueError("Clip directory escapes the owned data root")
    for attempt in range(8):
        token = str(uuid.uuid4())
        directory = root / token
        try:
            directory.mkdir()
        except FileExistsError:
            continue
        return token, directory
    raise FileExistsError("Could not allocate a unique clip directory")


def _run_ffmpeg(ffmpeg, source, target, arguments, timeout, byte_limit):
    subprocess.run(
        [str(ffmpeg), "-hide_banner", "-v", "error", "-nostdin", "-n",
         "-protocol_whitelist", "file,pipe", "-threads", "1", "-i", str(source),
         "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
         *arguments, "-threads", "1", "-fflags", "+bitexact", "-c:a", "pcm_f32le", "-f", "wav",
         "-fs", str(byte_limit), str(target)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _sync_file(path):
    with path.open("rb+") as output:
        os.fsync(output.fileno())


class AudioClips:
    """Prepare durable original-quality clips; completed exports are never pruned.

    Bounds are seconds rounded to the nearest sample (ties to even), end exclusive.
    Each selection is limited to 30 minutes and a 2 GiB float WAV, with at most
    64 channels at 768 kHz. SoundFile reads at most 65536 frames per block.
    Selected samples must remain finite when represented as float32.
    The FFmpeg fallback probes only 1 ms and decodes from the original beginning
    for sample-accurate trimming, with separate 30/180 second process deadlines.
    """

    def __init__(self, service):
        self.service = service

    def prepare(self, file_id, start, end, source_identity, reverse=False):
        if isinstance(file_id, bool) or not isinstance(file_id, int) or file_id <= 0:
            raise ValueError("file_id must be a positive integer")
        if not isinstance(source_identity, str) or not source_identity:
            raise ValueError("Source identity must be a nonempty string")
        if type(reverse) is not bool:
            raise ValueError("Reverse must be a boolean")
        start, end = _seconds(start, "start"), _seconds(end, "end")
        if end <= start:
            raise ValueError("Selection end must be after start")
        if end - start > MAX_SELECTION_SECONDS:
            raise ValueError("Selection exceeds the duration limit")
        source = Path(self.service.file_path(file_id)).resolve(strict=True)
        _check_source(self.service, file_id, source, source_identity)
        try:
            audio = sf.SoundFile(source, mode="r")
        except RuntimeError:
            audio = None

        directory = None
        owned_files = []
        published = False
        try:
            ffmpeg = None
            if audio is not None:
                sample_rate, channels = audio.samplerate, audio.channels
                if end > audio.frames / sample_rate:
                    raise ValueError("Selection exceeds source duration")
                start_frame, end_frame = _bounds(start, end, sample_rate, channels)
            else:
                ffmpeg = resolve_ffmpeg()
                if ffmpeg is None:
                    raise FileNotFoundError("FFmpeg is required for this source format")

            token, directory = _allocate_directory(self.service.data_root)
            temporary = directory / "audio.partial.wav"
            destination = directory / _safe_file_name(source, reverse)
            manifest_temporary = directory / "artifact.partial.json"
            manifest_path = directory / "artifact.json"
            owned_files.extend([temporary, destination, manifest_temporary, manifest_path])
            if audio is None:
                probe = directory / "probe.wav"
                owned_files.append(probe)
                _run_ffmpeg(ffmpeg, source, probe, ["-t", "0.001"], PROBE_TIMEOUT_SECONDS, 65536)
                with sf.SoundFile(probe) as info:
                    sample_rate, channels = info.samplerate, info.channels
                    if info.frames <= 0:
                        raise ValueError("Source contains no audio frames")
                probe.unlink()
                start_frame, end_frame = _bounds(start, end, sample_rate, channels)
                _check_source(self.service, file_id, source, source_identity)
                decode_end = end_frame + int(end > end_frame / sample_rate)
                _run_ffmpeg(
                    ffmpeg, source, temporary,
                    ["-af", f"atrim=start_sample={start_frame}:end_sample={decode_end},asetpts=PTS-STARTPTS"],
                    DECODE_TIMEOUT_SECONDS, MAX_OUTPUT_BYTES - WAV_HEADER_ALLOWANCE,
                )
                if decode_end != end_frame:
                    with sf.SoundFile(temporary, mode="r+") as decoded:
                        if decoded.frames != decode_end - start_frame:
                            raise ValueError("Selection exceeds source duration")
                        decoded.truncate(end_frame - start_frame)
                if reverse:
                    reversed_file = directory / "reverse.partial.wav"
                    owned_files.append(reversed_file)
                    with sf.SoundFile(temporary) as decoded, sf.SoundFile(
                        reversed_file, mode="w", samplerate=sample_rate, channels=channels, format="WAV", subtype="FLOAT"
                    ) as output:
                        if decoded.frames != end_frame - start_frame or decoded.samplerate != sample_rate or decoded.channels != channels:
                            raise ValueError("Decoded clip does not match the selected source frames and format")
                        for block in iter_range_blocks(decoded, 0, decoded.frames, reverse=True):
                            output.write(block)
                    reversed_file.replace(temporary)
            else:
                with sf.SoundFile(temporary, mode="w", samplerate=sample_rate,
                                  channels=channels, format="WAV", subtype="FLOAT") as output:
                    for block in iter_range_blocks(audio, start_frame, end_frame, reverse=reverse):
                        if not np.isfinite(block).all():
                            raise ValueError("Selected source samples must be finite float32 values")
                        output.write(block)
                audio.close()
                audio = None

            with sf.SoundFile(temporary) as output:
                if (output.frames != end_frame - start_frame or output.samplerate != sample_rate
                        or output.channels != channels or output.subtype != "FLOAT" or output.format not in {"WAV", "WAVEX"}):
                    raise ValueError("Decoded clip does not match the selected source frames and format")
                for block in output.blocks(blocksize=BLOCK_FRAMES, dtype="float32", always_2d=True):
                    if not np.isfinite(block).all():
                        raise ValueError("Decoded clip samples must be finite float32 values")
            byte_count = temporary.stat().st_size
            if byte_count > MAX_OUTPUT_BYTES:
                raise ValueError("Decoded clip exceeds the output byte limit")
            _sync_file(temporary)
            _check_source(self.service, file_id, source, source_identity)
            temporary.rename(destination)
            result = {"token": token, "path": str(destination), "duration": (end_frame - start_frame) / sample_rate,
                      "sampleRate": sample_rate, "channels": channels, "startFrame": start_frame,
                      "endFrame": end_frame, "sourceIdentity": source_identity}
            if reverse:
                result["reversed"] = True
            manifest = {**result, "fileName": destination.name, "bytes": byte_count,
                        "sourcePath": str(source), "fileId": file_id}
            with manifest_temporary.open("x", encoding="utf-8") as output:
                json.dump(manifest, output, ensure_ascii=False, allow_nan=False)
                output.flush()
                os.fsync(output.fileno())
            _check_source(self.service, file_id, source, source_identity)
            manifest_temporary.rename(manifest_path)
            published = True
            return result
        finally:
            if audio is not None:
                audio.close()
            if directory is not None and not published:
                for path in owned_files:
                    path.unlink(missing_ok=True)
                directory.rmdir()

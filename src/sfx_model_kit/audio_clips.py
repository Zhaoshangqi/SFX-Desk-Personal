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
from .pitch_shift import pitch_shift_wav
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


def _safe_file_name(source, reverse=False, pitch_semitones=0, channel="all"):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source.stem).strip(" .")[:80].rstrip(" .")
    stem = stem or "audio"
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem):
        stem = "_" + stem
    parts = [stem, "reverse" if reverse else "clip"]
    if pitch_semitones:
        parts.append(f"pitch{pitch_semitones:+g}st")
    if channel != "all":
        parts.append(channel)
    return "__".join(parts) + ".wav"


def _channel_index(channel, channels):
    if channel == "all":
        return None
    if channels != 2:
        raise ValueError("Left/right channel selection requires exactly two source channels")
    return 0 if channel == "left" else 1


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


def _write_selection(audio, path, start, end, *, reverse=False, channel_index=None, gain=None):
    with sf.SoundFile(path, mode="w", samplerate=audio.samplerate,
                      channels=audio.channels if channel_index is None else 1,
                      format="WAV", subtype="FLOAT") as output:
        for block in iter_range_blocks(audio, start, end, reverse=reverse):
            if channel_index is not None:
                block = block[:, channel_index:channel_index + 1]
            if not np.isfinite(block).all():
                raise ValueError("Selected source samples must be finite float32 values")
            if gain is not None:
                block *= gain
            output.write(block)


def _validate_clip_audio(audio, frames, sample_rate, channels):
    if (audio.frames != frames or audio.samplerate != sample_rate or audio.channels != channels
            or audio.subtype != "FLOAT" or audio.format not in {"WAV", "WAVEX"}):
        raise ValueError("Decoded clip does not match the selected source frames and format")


def _validate_and_measure(path, frames, sample_rate, channels, *, measure_peak):
    peak = 0.0
    with sf.SoundFile(path) as output:
        _validate_clip_audio(output, frames, sample_rate, channels)
        for block in iter_range_blocks(output, 0, frames):
            if not np.isfinite(block).all():
                raise ValueError("Decoded clip samples must be finite float32 values")
            if measure_peak:
                peak = max(peak, float(np.max(np.abs(block))))
    return peak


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
    Left/right extracts a single channel from stereo before pitch processing.
    Nonzero pitch uses the standalone DSP limits. Pitch and channel transforms
    apply uniform attenuation only if needed to keep sample peaks at or below 1.
    """

    def __init__(self, service):
        self.service = service

    def prepare(self, file_id, start, end, source_identity, reverse=False, pitch_semitones=0, channel="all"):
        if isinstance(file_id, bool) or not isinstance(file_id, int) or file_id <= 0:
            raise ValueError("file_id must be a positive integer")
        if not isinstance(source_identity, str) or not source_identity:
            raise ValueError("Source identity must be a nonempty string")
        if type(reverse) is not bool:
            raise ValueError("Reverse must be a boolean")
        if (isinstance(pitch_semitones, bool) or not isinstance(pitch_semitones, (int, float))
                or not -12 <= pitch_semitones <= 12):
            raise ValueError("pitch_semitones must be a finite number in [-12, 12]")
        if not isinstance(channel, str) or channel not in ("all", "left", "right"):
            raise ValueError('channel must be "all", "left", or "right"')
        start, end = _seconds(start, "start"), _seconds(end, "end")
        if end <= start:
            raise ValueError("Selection end must be after start")
        if end - start > MAX_SELECTION_SECONDS:
            raise ValueError("Selection exceeds the duration limit")
        checkpoint()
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
                channel_index = _channel_index(channel, channels)
            else:
                ffmpeg = resolve_ffmpeg()
                if ffmpeg is None:
                    raise FileNotFoundError("FFmpeg is required for this source format")

            token, directory = _allocate_directory(self.service.data_root)
            temporary = directory / "audio.partial.wav"
            destination = directory / _safe_file_name(source, reverse, pitch_semitones, channel)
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
                channel_index = _channel_index(channel, channels)
                _check_source(self.service, file_id, source, source_identity)
                checkpoint()
                decode_end = end_frame + int(end > end_frame / sample_rate)
                _run_ffmpeg(
                    ffmpeg, source, temporary,
                    ["-af", f"atrim=start_sample={start_frame}:end_sample={decode_end},asetpts=PTS-STARTPTS"],
                    DECODE_TIMEOUT_SECONDS, MAX_OUTPUT_BYTES - WAV_HEADER_ALLOWANCE,
                )
                if decode_end != end_frame or reverse or channel_index is not None:
                    # Reopening FFmpeg float WAVs for writing can move the data header.
                    selected_file = directory / "selected.partial.wav"
                    owned_files.append(selected_file)
                    with sf.SoundFile(temporary) as decoded:
                        if decode_end != end_frame and decoded.frames != decode_end - start_frame:
                            raise ValueError("Selection exceeds source duration")
                        _validate_clip_audio(decoded, decode_end - start_frame, sample_rate, channels)
                        _write_selection(decoded, selected_file, 0, end_frame - start_frame,
                                         reverse=reverse, channel_index=channel_index)
                    selected_file.replace(temporary)
            else:
                _write_selection(audio, temporary, start_frame, end_frame, reverse=reverse, channel_index=channel_index)
                audio.close()
                audio = None

            if pitch_semitones:
                ffmpeg = ffmpeg if ffmpeg is not None else resolve_ffmpeg()
                if ffmpeg is None:
                    raise FileNotFoundError("FFmpeg is required for nonzero pitch shift")
                pitched = directory / "pitch.partial.wav"
                owned_files.append(pitched)
                pitch_shift_wav(temporary, pitched, pitch_semitones, ffmpeg=ffmpeg)
                pitched.replace(temporary)

            output_channels = channels if channel_index is None else 1
            peak = _validate_and_measure(temporary, end_frame - start_frame, sample_rate, output_channels,
                                         measure_peak=bool(pitch_semitones or channel_index is not None))
            peak_gain = None
            if peak > 1.0:
                # Round toward zero so float32 gain cannot overshoot unity.
                gain = np.nextafter(np.float32(1 / peak), np.float32(0))
                gained = directory / "gain.partial.wav"
                owned_files.append(gained)
                with sf.SoundFile(temporary) as output:
                    _write_selection(output, gained, 0, output.frames, gain=gain)
                gained.replace(temporary)
                peak_gain = float(gain)
            byte_count = temporary.stat().st_size
            if byte_count > MAX_OUTPUT_BYTES:
                raise ValueError("Decoded clip exceeds the output byte limit")
            _sync_file(temporary)
            _check_source(self.service, file_id, source, source_identity)
            checkpoint()
            temporary.rename(destination)
            result = {"token": token, "path": str(destination), "duration": (end_frame - start_frame) / sample_rate,
                      "sampleRate": sample_rate, "channels": output_channels, "startFrame": start_frame,
                      "endFrame": end_frame, "sourceIdentity": source_identity}
            if reverse:
                result["reversed"] = True
            if pitch_semitones:
                result["pitchSemitones"] = pitch_semitones
            if channel_index is not None:
                result["channel"] = channel
            if peak_gain is not None:
                result["peakGain"] = peak_gain
            manifest = {**result, "fileName": destination.name, "bytes": byte_count,
                        "sourcePath": str(source), "fileId": file_id}
            with manifest_temporary.open("x", encoding="utf-8") as output:
                json.dump(manifest, output, ensure_ascii=False, allow_nan=False)
                output.flush()
                os.fsync(output.fileno())
            _check_source(self.service, file_id, source, source_identity)
            checkpoint()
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

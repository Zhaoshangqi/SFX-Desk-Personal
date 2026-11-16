from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import struct
from pathlib import Path
from typing import Iterator

import numpy as np
import soundfile as sf

from .isolated_process import ProcessError, ProcessExitError, run_isolated, run_process_bounded


TARGET_SAMPLE_RATE = 48_000
WINDOW_SECONDS = 10.0
WINDOW_SAMPLES = int(TARGET_SAMPLE_RATE * WINDOW_SECONDS)
MAX_DECODE_BYTES = 512 * 1024 * 1024
MAX_STDERR_BYTES = 128 * 1024
MAX_READ_FRAMES = 65536
MAX_READ_BYTES = 4 * 1024 * 1024
_SOUNDFILE_READ = sf.read


class FFmpegError(RuntimeError):
    pass


class FFmpegExitError(FFmpegError):
    pass


def run_ffmpeg_bounded(command, *, check_cancel=None, timeout=300.0,
                       max_output_bytes=MAX_DECODE_BYTES):
    try:
        return run_process_bounded(command, check_cancel=check_cancel, timeout=timeout,
                                   max_output_bytes=max_output_bytes)
    except ProcessExitError as error:
        raise FFmpegExitError(str(error)) from error
    except ProcessError as error:
        raise FFmpegError(str(error)) from error


def probe_audio_with_ffmpeg(path, ffmpeg, *, check_cancel=None):
    output, errors = run_ffmpeg_bounded([
        str(ffmpeg), "-hide_banner", "-nostdin", "-nostats", "-max_alloc", "33554432",
        "-protocol_whitelist", "file,pipe", "-format_whitelist", "wav,w64,ogg,mov,aac,asf,mp3,aiff,flac",
        "-probesize", "1048576", "-analyzeduration", "5000000", "-i", str(Path(path).resolve()),
        "-map", "0:a:0", "-c", "copy", "-t", "0", "-f", "ffmetadata", "pipe:1",
    ], check_cancel=check_cancel, timeout=15.0, max_output_bytes=1024 * 1024)
    diagnostic = errors.decode("utf-8", errors="replace").split("Stream mapping:", 1)[0]
    technical = {}
    duration = re.search(r"^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", diagnostic, re.MULTILINE)
    stream = re.search(r"^  Stream #0:\d+[^\r\n]*: Audio: [^\r\n]*?, (\d+) Hz, ([^,\r\n]+)", diagnostic, re.MULTILINE)
    if duration:
        hours, minutes, seconds = map(float, duration.groups())
        technical["duration_ms"] = round((hours * 3600 + minutes * 60 + seconds) * 1000)
    if stream:
        technical["sample_rate"] = int(stream[1])
        layout = stream[2].strip()
        channels = {"mono": 1, "stereo": 2, "quad": 4, "hexagonal": 6, "octagonal": 8}.get(layout)
        numbered = re.fullmatch(r"(\d+) channels(?: .*)?", layout)
        surround = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?(?:\([^)]*\))?", layout)
        if numbered:
            channels = int(numbered[1])
        elif surround:
            channels = sum(int(value or 0) for value in surround.groups())
        if channels:
            technical["channels"] = channels
    warnings = ["FFmpeg header duration may be estimated; it is not a decoded sample count"]
    return {"technical": technical, "metadata": output.decode("utf-8", errors="strict"), "warnings": warnings}


def resolve_ffmpeg() -> Path | None:
    if getattr(sys, "frozen", False):
        runtime_root = getattr(sys, "_MEIPASS", None)
        if not runtime_root:
            return None
        bundled_ffmpeg = (
            Path(runtime_root).resolve().parent.parent
            / "models"
            / "tools"
            / "ffmpeg"
            / "ffmpeg.exe"
        )
        return bundled_ffmpeg.resolve() if bundled_ffmpeg.is_file() else None

    project_root = Path(__file__).resolve().parents[2]
    configured_model_root = os.environ.get("SFX_MODEL_ROOT")
    candidates = [
        os.environ.get("SFX_FFMPEG"),
        shutil.which("ffmpeg"),
        (
            Path(configured_model_root) / "tools" / "ffmpeg" / "ffmpeg.exe"
            if configured_model_root
            else None
        ),
        project_root / "models" / "tools" / "ffmpeg" / "ffmpeg.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    return None


def load_audio_with_ffmpeg(path: str | Path, ffmpeg: Path, *, check_cancel=None,
                           timeout=300.0, max_output_bytes=MAX_DECODE_BYTES) -> tuple[np.ndarray, int]:
    output, errors = run_ffmpeg_bounded(
        [
            str(ffmpeg),
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(Path(path)),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-",
        ],
        check_cancel=check_cancel, timeout=timeout, max_output_bytes=max_output_bytes,
    )
    if errors.strip():
        message = errors.decode("utf-8", errors="replace").strip()
        raise FFmpegError(f"FFmpeg reported decode errors for {path}: {message}")
    if len(output) % 4:
        raise ValueError(f"FFmpeg returned an incomplete float32 sample: {path}")
    waveform = np.frombuffer(output, dtype="<f4")
    if waveform.size == 0:
        raise ValueError(f"Audio file is empty: {path}")
    return np.ascontiguousarray(waveform, dtype=np.float32), TARGET_SAMPLE_RATE


def mix_audio_mono(waveform: np.ndarray) -> np.ndarray:
    channels = waveform.shape[1]
    if channels not in (1, 2):
        return waveform.mean(axis=1, dtype=np.float32)
    mono = np.empty(waveform.shape[0], dtype=np.float32)
    np.add(waveform[:, 0], np.float32(0), out=mono)
    if channels == 2:
        np.add(mono, waveform[:, 1], out=mono)
        np.multiply(mono, np.float32(0.5), out=mono)
    return mono


class AudioMemoryLimitError(ValueError):
    pass


class SoundFileDecodeError(RuntimeError):
    pass


def _check_mono_budget(frames, limit):
    if frames < 0 or frames * np.dtype(np.float32).itemsize > limit:
        raise AudioMemoryLimitError(f'Audio mono allocation limit exceeded ({frames} frames, {limit} bytes); no partial result returned')


def _read_soundfile_mono(path, *, check_cancel=None, max_output_bytes=None):
    """Preallocate only full mono PCM and bound multichannel working blocks.

    An explicitly replaced sf.read remains a supported legacy decoder/test seam;
    the real SoundFile reader always uses bounded reads on one open handle.
    """
    limit = MAX_DECODE_BYTES if max_output_bytes is None else max_output_bytes
    if sf.read is not _SOUNDFILE_READ:
        try:
            waveform, sample_rate = sf.read(str(Path(path)), dtype='float32', always_2d=True)
        except (RuntimeError, TypeError) as error:
            raise SoundFileDecodeError(str(error)) from error
        if check_cancel is not None:
            check_cancel()
        _check_mono_budget(waveform.shape[0], limit)
        if not waveform.shape[0]:
            raise ValueError(f'Audio file is empty: {path}')
        return np.nan_to_num(mix_audio_mono(waveform), copy=False), int(sample_rate)
    try:
        source = sf.SoundFile(str(Path(path)))
    except (RuntimeError, TypeError) as error:
        raise SoundFileDecodeError(str(error)) from error
    with source:
        frames, channels, rate = int(source.frames), int(source.channels), int(source.samplerate)
        _check_mono_budget(frames, limit)
        if not frames:
            raise ValueError(f'Audio file is empty: {path}')
        if channels <= 0 or channels * 4 > MAX_READ_BYTES:
            raise AudioMemoryLimitError('Audio channel block allocation limit exceeded')
        try:
            mono = np.empty(frames, dtype=np.float32)
        except MemoryError as error:
            raise AudioMemoryLimitError(f'Cannot allocate full audio mono array ({frames * 4} bytes)') from error
        block_frames = min(MAX_READ_FRAMES, MAX_READ_BYTES // (channels * 4))
        offset = 0
        while offset < frames:
            if check_cancel is not None:
                check_cancel()
            count = min(block_frames, frames - offset)
            try:
                block = source.read(count, dtype='float32', always_2d=True)
            except (RuntimeError, TypeError) as error:
                raise SoundFileDecodeError(str(error)) from error
            if check_cancel is not None:
                check_cancel()
            if block.shape != (count, channels):
                raise ValueError(f'Incomplete audio decode: expected {frames} frames; no partial result returned')
            mono[offset:offset + count] = np.nan_to_num(mix_audio_mono(block), copy=False)
            del block
            offset += count
        if check_cancel is not None:
            check_cancel()
        return mono, rate


def _is_network_path(path):
    import ntpath

    text = os.fspath(path)
    if text[:8].upper() == '\\\\?\\UNC\\':
        return True
    if text.startswith('\\\\?\\'):
        text = text[4:]
    if text.startswith(('\\\\', '//')):
        return True
    if os.name == 'nt':
        import ctypes

        drive = ntpath.splitdrive(ntpath.abspath(text))[0]
        return bool(drive) and ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive + '\\')) == 4
    return False


def _isolated_decode(payload):
    try:
        mono, rate = _read_soundfile_mono(payload['path'], max_output_bytes=payload['max_output_bytes'])
    except SoundFileDecodeError as error:
        print(str(error), file=sys.stderr, flush=True)
        raise SystemExit(2)
    except ValueError as error:
        print(str(error), file=sys.stderr, flush=True)
        raise SystemExit(3)
    sys.stdout.buffer.write(struct.pack('<Q', rate))
    sys.stdout.buffer.write(memoryview(mono).cast('B'))
    sys.stdout.buffer.flush()


def _read_isolated_mono(path, check_cancel):
    try:
        output, _ = run_isolated(
            'sfx_model_kit.audio', '_isolated_decode',
            {'path': os.fspath(path), 'max_output_bytes': MAX_DECODE_BYTES},
            check_cancel=check_cancel, max_output_bytes=MAX_DECODE_BYTES + 8,
        )
    except ProcessExitError as error:
        if error.returncode == 2:
            raise SoundFileDecodeError(str(error)) from error
        if error.returncode == 3:
            raise ValueError(str(error)) from error
        raise
    if len(output) <= 8 or (len(output) - 8) % 4:
        raise ValueError('Incomplete isolated audio result; no partial result returned')
    rate = struct.unpack_from('<Q', output)[0]
    if rate <= 0:
        raise ValueError('Invalid isolated audio sample rate')
    return np.frombuffer(output, dtype=np.float32, offset=8), rate


def load_audio_mono(path: str | Path, *, check_cancel=None, source_io=None) -> tuple[np.ndarray, int]:
    if check_cancel is not None:
        check_cancel()
    try:
        if check_cancel is not None and _is_network_path(path):
            if source_io is not None:
                return source_io.decode(path, check_cancel)
            return _read_isolated_mono(path, check_cancel)
        return _read_soundfile_mono(path, check_cancel=check_cancel)
    except SoundFileDecodeError as soundfile_error:
        ffmpeg = resolve_ffmpeg()
        if ffmpeg is None:
            raise RuntimeError(
                f"SoundFile could not decode {path}, and FFmpeg was not found"
            ) from soundfile_error
        return load_audio_with_ffmpeg(path, ffmpeg, check_cancel=check_cancel)


def resample_audio(
    waveform: np.ndarray,
    sample_rate: int,
    target_sample_rate: int = TARGET_SAMPLE_RATE,
) -> np.ndarray:
    mono = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        raise ValueError("Waveform must contain at least one sample")
    if sample_rate <= 0 or target_sample_rate <= 0:
        raise ValueError("Sample rate must be positive")
    _check_mono_budget((mono.size * target_sample_rate + sample_rate - 1) // sample_rate, MAX_DECODE_BYTES)
    if sample_rate == target_sample_rate:
        return np.ascontiguousarray(mono)
    common_divisor = math.gcd(sample_rate, target_sample_rate)
    up_factor = target_sample_rate // common_divisor
    down_factor = sample_rate // common_divisor
    from scipy.signal import resample_poly

    try:
        resampled = resample_poly(mono, up_factor, down_factor)
    except MemoryError as error:
        raise AudioMemoryLimitError('Cannot allocate complete resampling output; no partial result returned') from error
    return np.ascontiguousarray(resampled, dtype=np.float32)


def repeat_pad(waveform: np.ndarray, length: int = WINDOW_SAMPLES) -> np.ndarray:
    samples = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        raise ValueError("Waveform must contain at least one sample")
    if samples.size >= length:
        return np.ascontiguousarray(samples[:length])
    repeat_count = max(1, length // samples.size)
    repeated = np.tile(samples, repeat_count)
    if repeated.size < length:
        repeated = np.pad(repeated, (0, length - repeated.size))
    return np.ascontiguousarray(repeated[:length], dtype=np.float32)


def iter_model_windows(
    waveform: np.ndarray,
    sample_rate: int,
    hop_seconds: float = 5.0,
) -> Iterator[tuple[float, float, np.ndarray]]:
    resampled = resample_audio(waveform, sample_rate)
    if resampled.size <= WINDOW_SAMPLES:
        duration = resampled.size / TARGET_SAMPLE_RATE
        yield 0.0, duration, repeat_pad(resampled)
        return

    hop_samples = max(1, int(round(hop_seconds * TARGET_SAMPLE_RATE)))
    last_start = resampled.size - WINDOW_SAMPLES
    starts = list(range(0, last_start + 1, hop_samples))
    if starts[-1] != last_start:
        starts.append(last_start)
    for start_sample in starts:
        end_sample = start_sample + WINDOW_SAMPLES
        yield (
            start_sample / TARGET_SAMPLE_RATE,
            end_sample / TARGET_SAMPLE_RATE,
            np.ascontiguousarray(resampled[start_sample:end_sample]),
        )

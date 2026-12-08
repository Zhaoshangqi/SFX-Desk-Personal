from __future__ import annotations

import os
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from .audio import resolve_ffmpeg
from .preview_cancellation import run_ffmpeg
from .request_context import checkpoint


_MAX_FILE_BYTES = 512 * 1024**2
_MAX_SECONDS = 30 * 60
_BLOCK_FRAMES = 65_536
_WAV_HEADER_ALLOWANCE = 4096
_LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"
_MAX_HIT_MS = 20
_HIT_QUIET_FRACTION = 1e-5


def _wav_info(audio: sf.SoundFile) -> tuple[int, int, int]:
    if audio.format not in ("WAV", "WAVEX") or audio.subtype != "FLOAT":
        raise ValueError("Pitch shift requires a float32 WAV or WAVEX file")
    return audio.frames, audio.samplerate, audio.channels


def _validate_samples(audio: sf.SoundFile, window: int = 0):
    remaining = audio.frames
    peaks = np.zeros(audio.channels, dtype=np.float32)
    envelope = []
    block_frames = _BLOCK_FRAMES if not window else _BLOCK_FRAMES // window * window
    while remaining:
        checkpoint()
        count = min(remaining, block_frames)
        samples = audio.read(count, dtype="float32", always_2d=True)
        if len(samples) != count:
            raise ValueError("Incomplete pitch shift WAV frames")
        if not np.isfinite(samples).all():
            raise ValueError("Pitch shift WAV samples must be finite float32 values")
        np.abs(samples, out=samples)
        np.maximum(peaks, samples.max(axis=0), out=peaks)
        if window:
            whole = count // window * window
            envelope.append(samples[:whole].reshape(-1, window, audio.channels).max(axis=(1, 2)))
            if whole != count:
                envelope.append(np.array([samples[whole:].max()], dtype=np.float32))
        remaining -= count
    checkpoint()
    return peaks, np.concatenate(envelope) if envelope else None


def _source_info(source: Path, semitones: float):
    if not source.is_file():
        raise ValueError("Pitch shift source must be a regular file")
    if source.stat().st_size > _MAX_FILE_BYTES:
        raise ValueError("Pitch shift source exceeds the WAV byte limit")
    try:
        audio = sf.SoundFile(source, mode="r")
    except sf.LibsndfileError as error:
        raise ValueError("Pitch shift source is not a readable float32 WAV") from error
    with audio:
        frames, rate, channels = _wav_info(audio)
        if frames <= 0:
            raise ValueError("Pitch shift source is empty")
        if not 8_000 <= rate <= 192_000:
            raise ValueError("Pitch shift sample rate must be 8 to 192 kHz")
        if not 1 <= channels <= 8:
            raise ValueError("Pitch shift requires 1 to 8 channels")
        if semitones and frames * 10 < rate:
            raise ValueError("Nonzero pitch shift requires at least 100 ms of audio")
        if frames > rate * _MAX_SECONDS or frames * channels * 4 + _WAV_HEADER_ALLOWANCE > _MAX_FILE_BYTES:
            raise ValueError("Pitch shift source exceeds the duration or WAV byte limit")
        peaks, envelope = _validate_samples(audio, max(1, round(rate / 1000)) if semitones else 0)
        return (frames, rate, channels), peaks, envelope


def _copy_wav(source: Path, staged: Path) -> None:
    with source.open("rb") as reader, staged.open("xb") as writer:
        while True:
            checkpoint()
            block = reader.read(1024**2)
            if not block:
                return
            writer.write(block)


def _isolated_hits(envelope, window, frames, stretch):
    # A relative floor lets weak hits on quiet material take the same path as loud ones.
    active = envelope > float(envelope.max()) * _HIT_QUIET_FRACTION
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    hits = []
    for index in range(0, len(edges), 2):
        if index % 4096 == 0:
            checkpoint()
        start, end = map(int, edges[index:index + 2])
        if end - start > _MAX_HIT_MS or index and start - edges[index - 1] < 4:
            continue
        # Leave space for the lengthened attack at a downward shift, plus a quiet guard.
        if index + 2 < len(edges) and edges[index + 2] - start < max(end - start, (end - start) * stretch) + 4:
            continue
        hits.append((start * window, min(frames, end * window)))
    return hits


def _read_frames(audio, count):
    block = audio.read(count, dtype="float32", always_2d=True)
    if len(block) != count:
        raise ValueError("Incomplete pitch shift WAV frames")
    return block


def _copy_frames(reader, writer, count):
    while count:
        checkpoint()
        size = min(count, _BLOCK_FRAMES)
        writer.write(_read_frames(reader, size))
        count -= size


def _render_with_hits(source, staged, semitones, info, executable, hits, stretch):
    from scipy.signal import firwin, resample_poly

    frames, rate, channels = info
    bed, shifted_bed = staged.with_name("bed.wav"), staged.with_name("shifted-bed.wav")
    options = dict(samplerate=rate, channels=channels, subtype="FLOAT")
    with sf.SoundFile(source) as raw, sf.SoundFile(bed, "w", format=raw.format, **options) as cleaned:
        cursor = 0
        for start, end in hits:
            checkpoint()
            _copy_frames(raw, cleaned, start - cursor)
            cleaned.write(np.zeros((end - start, channels), dtype=np.float32))
            raw.seek(end)
            cursor = end
        _copy_frames(raw, cleaned, frames - cursor)
    _render(bed, shifted_bed, semitones, info, executable)
    bed.unlink()

    ratio = Fraction(stretch).limit_denominator(2048)
    factor = max(ratio.numerator, ratio.denominator)
    kernel = firwin(20 * factor + 1, 1 / factor, window=("kaiser", 5.0)).astype(np.float32) if factor > 1 else None
    with sf.SoundFile(source) as raw, sf.SoundFile(shifted_bed) as shifted:
        if _wav_info(shifted) != info:
            raise ValueError("Pitch shift result did not preserve frame count, sample rate and channels")
        with sf.SoundFile(staged, "w", format=shifted.format, **options) as output:
            cursor = 0
            for start, end in hits:
                checkpoint()
                raw.seek(start)
                attack = _read_frames(raw, end - start)
                # Transpose only the attack grains; keep each onset on the source timeline.
                transposed = (resample_poly(attack, ratio.numerator, ratio.denominator, axis=0, window=kernel)
                              if kernel is not None else attack)
                transposed = transposed[:frames - start]
                if np.any(np.max(np.abs(transposed), axis=0) < np.max(np.abs(attack), axis=0) * .001):
                    raise ValueError("Pitch shift could not preserve an isolated attack")
                _copy_frames(shifted, output, start - cursor)
                output.write(_read_frames(shifted, len(transposed)) + transposed)
                cursor = start + len(transposed)
            _copy_frames(shifted, output, frames - cursor)


def _resolve_executable(ffmpeg: str | Path | None) -> Path:
    executable = Path(ffmpeg).resolve() if ffmpeg is not None else resolve_ffmpeg()
    if executable is None or not executable.is_file():
        raise FileNotFoundError("FFmpeg is required for nonzero pitch shift")
    with executable.open("rb") as binary:
        if binary.read(len(_LFS_POINTER_PREFIX)) == _LFS_POINTER_PREFIX:
            raise FileNotFoundError("FFmpeg is an LFS placeholder; provide the bundled executable via ffmpeg or SFX_FFMPEG")
    return executable


def _render(
    source: Path, staged: Path, semitones: float, info: tuple[int, int, int], executable: Path
) -> None:
    frames, rate, channels = info
    shifted_rate = round(rate * 2 ** (semitones / 12))

    # Feed guard samples through WSOLA so it can flush its final analysis windows.
    # Inverse tempo and sample-rate ratios cancel; trim by samples, not timestamps.
    filters = (
        f"apad=pad_len={rate // 4},atempo={rate / shifted_rate:.17g},"
        f"asetrate={shifted_rate},aresample={rate},atrim=end_sample={frames}"
    )
    command = [
        str(executable), "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-xerror",
        "-max_alloc", "33554432", "-filter_threads", "1", "-protocol_whitelist", "file",
        "-threads", "1", "-err_detect", "explode", "-f", "wav", "-i", str(source),
        "-map", "0:a:0", "-map_metadata", "-1", "-af", filters, "-threads", "1",
        "-c:a", "pcm_f32le", "-fflags", "+bitexact", "-f", "wav",
        "-fs", str(frames * channels * 4 + _WAV_HEADER_ALLOWANCE), str(staged),
    ]
    try:
        run_ffmpeg(command)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
        stderr = getattr(error, "stderr", None)
        detail = stderr.decode("utf-8", "replace").strip() if stderr else ""
        raise RuntimeError(f"FFmpeg pitch shift failed: {detail[-2048:] or error}") from error
    if not staged.is_file():
        raise RuntimeError("FFmpeg pitch shift failed: no output WAV was produced")


def pitch_shift_wav(
    source: str | Path, target: str | Path, semitones: float, *, ffmpeg: str | Path | None = None
) -> Path:
    """Render a private cropped/reversed float32 WAV to a new local target WAV.

    The caller owns both temp paths and must keep the source stable. The target's
    parent must exist; the target is never overwritten. Returns its absolute path.
    Preserves exact frames, sample rate and channel count. Accepts finite pitch in
    [-12, 12], 8-192 kHz, 1-8 channels, and at most 30 minutes and 512 MiB. Nonzero
    pitch needs at least 100 ms and a resolvable FFmpeg rate change. Zero pitch
    copies the WAV byte-for-byte. Quiet-separated short attacks are transposed
    at their original onsets; the sustained bed uses FFmpeg tempo correction.
    Cooperates with, but does not commit, the active request context.
    """
    if (isinstance(semitones, bool) or not isinstance(semitones, (int, float))
            or not -12 <= semitones <= 12):
        raise ValueError("Pitch semitones must be a finite number in [-12, 12]")

    checkpoint()
    source = Path(source).resolve(strict=True)
    target = Path(target)
    target = target.parent.resolve(strict=True) / target.name
    if os.path.lexists(target):
        raise FileExistsError(f"Pitch shift target already exists: {target}")
    info, source_peaks, envelope = _source_info(source, semitones)

    with TemporaryDirectory(prefix=".pitch-", dir=target.parent) as directory:
        staged = Path(directory) / "audio.wav"
        if semitones:
            frames, rate, _ = info
            shifted_rate = round(rate * 2 ** (semitones / 12))
            if shifted_rate == rate:
                raise ValueError("Nonzero pitch shift is too small for FFmpeg's sample-rate resolution")
            executable = _resolve_executable(ffmpeg)
            stretch = rate / shifted_rate
            hits = _isolated_hits(envelope, max(1, round(rate / 1000)), frames, stretch)
            if hits:
                _render_with_hits(source, staged, semitones, info, executable, hits, stretch)
            else:
                _render(source, staged, semitones, info, executable)
        else:
            _copy_wav(source, staged)

        checkpoint()
        if staged.stat().st_size > _MAX_FILE_BYTES:
            raise ValueError("Pitch shift result exceeds the WAV byte limit")
        with sf.SoundFile(staged, mode="r") as output:
            if _wav_info(output) != info:
                raise ValueError("Pitch shift result did not preserve frame count, sample rate and channels")
            output_peaks, _ = _validate_samples(output)
            if semitones and np.any(output_peaks < source_peaks * .001):
                raise ValueError("Pitch shift suppressed a non-silent source channel")
        checkpoint()
        if os.name == "nt":
            staged.rename(target)
        else:
            os.link(staged, target)  # Unlike POSIX rename, link refuses to overwrite.
    return target

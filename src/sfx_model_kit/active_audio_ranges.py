"""Read-only peak detection for an already-decoded audition file."""

import math
from os import PathLike, fspath

import numpy as np
import soundfile as sf

from .request_context import checkpoint


_READ_BLOCK_BYTES = 1024 * 1024
_READ_BLOCK_FRAMES = 65536
_MAX_RANGES = 32768


def _validate_setting(name, value, minimum, maximum):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not minimum <= value <= maximum or not -math.inf < value < math.inf):
        raise ValueError(f"{name} must be a finite number in [{minimum}, {maximum}]")


def _active_windows(audio, window_frames, threshold_dbfs):
    read_size = min(_READ_BLOCK_FRAMES, _READ_BLOCK_BYTES // (audio.channels * 4))
    if read_size < 1:
        raise ValueError("Decoded audio frame exceeds the active range read limit")

    position = window_start = 0
    window_end = min(audio.frames, window_frames)
    peak = 0.0
    while position < audio.frames:
        checkpoint()
        count = min(read_size, audio.frames - position)
        block = audio.read(count, dtype="float32", always_2d=True)
        checkpoint()
        if len(block) != count:
            raise ValueError("Decoded audio ended early during active range analysis")
        np.abs(block, out=block)
        offset = 0
        while offset < count:
            take = min(count - offset, window_end - position)
            block_peak = float(np.max(block[offset:offset + take]))
            if not math.isfinite(block_peak):
                raise ValueError("Decoded audio contains a non-finite sample")
            peak = max(peak, block_peak)
            offset += take
            position += take
            if position == window_end:
                if peak > 0 and 20 * math.log10(peak) >= threshold_dbfs:
                    yield window_start, window_end
                peak = 0.0
                window_start = window_end
                window_end = min(audio.frames, window_end + window_frames)


def detect_active_audio_ranges(
    path: str | PathLike[str],
    *,
    threshold_dbfs: float = -50.0,
    window_ms: float = 10.0,
    min_quiet_ms: float = 50.0,
    padding_ms: float = 20.0,
) -> list[tuple[float, float]]:
    """Return sorted, disjoint [start, end) seconds in decoded playback order.

    Each 10-20 ms window is active if any channel reaches threshold_dbfs
    (peak dBFS, full scale = 1.0). Exact silence is always inactive. Gaps no
    longer than min_quiet_ms are filled. Both edges receive padding_ms;
    touching ranges coalesce and endpoints are clipped to the decoded file.
    Durations round to the nearest frame. Empty or silent audio returns [].

    No source offset, reverse mapping, or audio edits are performed. Unreadable
    or invalid audio and more than 32,768 result ranges raise ValueError.
    The current request's cancellation propagates without returning partial
    results.
    """
    checkpoint()
    _validate_setting("threshold_dbfs", threshold_dbfs, -math.inf, 0.0)
    _validate_setting("window_ms", window_ms, 10.0, 20.0)
    _validate_setting("min_quiet_ms", min_quiet_ms, 0.0, math.inf)
    _validate_setting("padding_ms", padding_ms, 0.0, math.inf)

    ranges = []
    try:
        with sf.SoundFile(fspath(path), mode="r") as audio:
            frames, rate = audio.frames, audio.samplerate
            if frames < 0 or rate <= 0 or audio.channels <= 0:
                raise ValueError("Invalid decoded audio metadata")
            duration_ms = 1000 * frames / rate
            pad = min(frames, round(min(padding_ms, duration_ms) * rate / 1000))
            quiet = min(frames, round(min(min_quiet_ms, duration_ms) * rate / 1000))
            window = max(1, round(window_ms * rate / 1000))
            # Padding joins a gap when the two padded edges touch or overlap.
            join_gap = max(quiet, 2 * pad)
            active_start = active_end = None

            def append_range():
                if len(ranges) >= _MAX_RANGES:
                    raise ValueError("Decoded audio has too many active ranges")
                ranges.append((max(0, active_start - pad) / rate,
                               min(frames, active_end + pad) / rate))

            for start, end in _active_windows(audio, window, threshold_dbfs):
                if active_end is None or start - active_end > join_gap:
                    if active_end is not None:
                        append_range()
                    active_start = start
                active_end = end
            if active_end is not None:
                append_range()
    except (OSError, sf.SoundFileError) as error:
        raise ValueError("Cannot read decoded audio for active range analysis") from error
    checkpoint()
    return ranges

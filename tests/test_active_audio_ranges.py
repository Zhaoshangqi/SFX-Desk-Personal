import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import active_audio_ranges
from sfx_model_kit.active_audio_ranges import detect_active_audio_ranges
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


def _wav(tmp_path, samples, sample_rate=1000):
    path = tmp_path / "decoded.wav"
    sf.write(path, samples, sample_rate, subtype="FLOAT")
    return path


def test_peak_detector_preserves_single_sample_and_does_not_mix_channels(tmp_path):
    samples = np.full((60, 2), 0.009, dtype=np.float32)
    samples[12] = [0.0, -0.012]
    samples[45] = [-0.012, 0.012]
    path = _wav(tmp_path, samples)
    original = path.read_bytes()

    assert detect_active_audio_ranges(
        path, threshold_dbfs=-40, min_quiet_ms=0, padding_ms=0
    ) == [(0.01, 0.02), (0.04, 0.05)]
    assert detect_active_audio_ranges(path, threshold_dbfs=-30) == []
    assert path.read_bytes() == original


def test_short_gaps_join_before_padding_and_long_gap_remains(tmp_path):
    samples = np.zeros(153)
    samples[10:20] = samples[40:50] = samples[100:110] = 0.5

    assert detect_active_audio_ranges(
        _wav(tmp_path, samples), min_quiet_ms=20, padding_ms=15
    ) == [(0.0, 0.065), (0.085, 0.125)]


@pytest.mark.parametrize("padding_ms", [10, 11])
def test_touching_or_overlapping_padded_ranges_merge(tmp_path, padding_ms):
    samples = np.zeros(47)
    samples[:10] = samples[30:40] = 0.5

    assert detect_active_audio_ranges(
        _wav(tmp_path, samples), min_quiet_ms=0, padding_ms=padding_ms
    ) == [(0.0, 0.047)]


def test_final_partial_window_stays_in_decoded_playback_coordinates(tmp_path):
    # The original onset is now at the end of the reversed audition.
    samples = np.zeros(1250)
    samples[0] = 0.5
    path = _wav(tmp_path, samples[::-1], sample_rate=48000)

    assert detect_active_audio_ranges(
        path, window_ms=20, min_quiet_ms=0, padding_ms=0
    ) == [(0.02, 1250 / 48000)]


def test_active_input_shorter_than_one_window(tmp_path):
    path = _wav(tmp_path, [0.0, -1.0, 0.0])

    assert detect_active_audio_ranges(path, threshold_dbfs=0) == [(0.0, 0.003)]


@pytest.mark.parametrize("frame_count", [0, 5, 37])
def test_silence_is_empty_even_with_padding(tmp_path, frame_count):
    assert detect_active_audio_ranges(
        _wav(tmp_path, np.zeros(frame_count)), padding_ms=100
    ) == []


def test_unreadable_input_is_not_reported_as_silence(tmp_path):
    path = tmp_path / "invalid.wav"
    with pytest.raises(ValueError, match="decoded audio"):
        detect_active_audio_ranges(path)
    path.write_bytes(b"This is not a WAV.")
    with pytest.raises(ValueError, match="decoded audio"):
        detect_active_audio_ranges(path)


@pytest.mark.parametrize("sample", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_decoded_sample_is_rejected(tmp_path, sample):
    with pytest.raises(ValueError, match="non-finite"):
        detect_active_audio_ranges(_wav(tmp_path, [sample]))


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("threshold_dbfs", float("-inf")),
        ("threshold_dbfs", 1),
        ("window_ms", 9),
        ("window_ms", 21),
        ("window_ms", True),
        ("min_quiet_ms", -1),
        ("padding_ms", float("nan")),
        ("padding_ms", "20"),
    ],
)
def test_invalid_settings_are_rejected_before_open(tmp_path, option, value):
    with pytest.raises(ValueError, match=option):
        detect_active_audio_ranges(tmp_path / "missing.wav", **{option: value})


def test_streaming_preserves_window_alignment_with_bounded_reads(tmp_path, monkeypatch):
    samples = np.zeros((43, 2))
    samples[[3, 11, 41], 1] = 0.5
    path = _wav(tmp_path, samples)
    monkeypatch.setattr(active_audio_ranges, "_READ_BLOCK_BYTES", 24)
    read = sf.SoundFile.read
    reads = []

    def bounded_read(audio, frames, **kwargs):
        assert 0 < frames <= 3
        reads.append(frames)
        return read(audio, frames, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "read", bounded_read)
    assert detect_active_audio_ranges(
        path, min_quiet_ms=0, padding_ms=0
    ) == [(0.0, 0.02), (0.04, 0.043)]
    assert sum(reads) == len(samples)


def test_short_read_is_not_reported_as_a_complete_analysis(tmp_path, monkeypatch):
    path = _wav(tmp_path, np.ones(30))
    read = sf.SoundFile.read

    def short_read(audio, frames, **kwargs):
        return read(audio, frames - 1, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "read", short_read)
    with pytest.raises(ValueError, match="ended early"):
        detect_active_audio_ranges(path)


def test_range_allocation_is_bounded_without_returning_partial_ranges(tmp_path, monkeypatch):
    samples = np.zeros(70)
    samples[0] = samples[30] = samples[60] = 0.5
    monkeypatch.setattr(active_audio_ranges, "_MAX_RANGES", 2)

    with pytest.raises(ValueError, match="too many active ranges"):
        detect_active_audio_ranges(_wav(tmp_path, samples), min_quiet_ms=0, padding_ms=0)


def test_cancelled_request_does_not_open_audio(tmp_path):
    context = RequestContext()
    context.cancel()

    with request_context(context), pytest.raises(RequestCancelled):
        detect_active_audio_ranges(tmp_path / "missing.wav")


def test_running_request_checks_cancellation_between_reads(tmp_path, monkeypatch):
    path = _wav(tmp_path, np.ones(70_000))
    context = RequestContext()
    read = sf.SoundFile.read
    reads = []

    def cancel_after_first_read(audio, frames, **kwargs):
        block = read(audio, frames, **kwargs)
        reads.append(frames)
        context.cancel()
        return block

    monkeypatch.setattr(sf.SoundFile, "read", cancel_after_first_read)
    context.start()
    with request_context(context), pytest.raises(RequestCancelled):
        detect_active_audio_ranges(path)
    assert len(reads) == 1
    assert reads[0] < 70_000
    assert not context.committed

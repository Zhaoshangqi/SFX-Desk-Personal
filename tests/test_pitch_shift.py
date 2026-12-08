from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import pitch_shift
from sfx_model_kit.active_audio_ranges import detect_active_audio_ranges
from sfx_model_kit.pitch_shift import pitch_shift_wav
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context


def _paths(tmp_path, samples, rate=48_000, *, format="WAV", subtype="FLOAT"):
    source, target = tmp_path / "cropped.wav", tmp_path / "shifted.wav"
    sf.write(source, samples, rate, format=format, subtype=subtype)
    return source, target


def _peak_hz(samples, rate):
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return np.argmax(spectrum) * rate / len(samples)


@pytest.mark.parametrize("semitones", [-12, 12])
def test_isolated_one_ms_hit_survives_pitch_shift_at_its_onset(tmp_path, semitones):
    rate = 48_000
    samples = np.zeros(9_600, dtype="float32")
    onset = 1_440
    samples[onset:onset + 48] = .8 * np.sin(2 * np.pi * np.arange(48) / 48)
    source, target = _paths(tmp_path, samples, rate)
    before, modified = source.read_bytes(), source.stat().st_mtime_ns

    pitch_shift_wav(source, target, semitones)
    shifted, output_rate = sf.read(target, dtype="float32")
    assert (shifted.shape, output_rate) == (samples.shape, rate)
    assert np.max(np.abs(shifted)) >= .25
    active = np.flatnonzero(np.abs(shifted) >= .05)
    assert active[0] == pytest.approx(onset, abs=rate * .005)
    assert active[-1] < onset + rate * .008
    assert source.read_bytes() == before
    assert source.stat().st_mtime_ns == modified


@pytest.mark.parametrize(("semitones", "ratio"), [(-12, .5), (12, 2)])
def test_short_stereo_attacks_keep_frequency_activity_and_channel(tmp_path, semitones, ratio):
    rate = 48_000
    samples = np.zeros((rate // 10, 2), dtype="float32")
    hits = [(480, 4_000, .6), (3_600, 3_000, .0015)]
    for channel, (onset, frequency, level) in enumerate(hits):
        time = np.arange(288) / rate
        samples[onset:onset + len(time), channel] = level * np.sin(2 * np.pi * frequency * time) * np.hanning(len(time))
    source, target = _paths(tmp_path, samples, rate)

    pitch_shift_wav(source, target, semitones)
    output, output_rate = sf.read(target, dtype="float32")
    assert (output.shape, output_rate) == (samples.shape, rate)
    for channel, (onset, frequency, level) in enumerate(hits):
        active = np.flatnonzero(np.abs(output[:, channel]) > level * .05)
        assert onset <= active[0] < onset + rate * .004
        assert active[-1] < onset + rate * .013
        spectrum = np.abs(np.fft.rfft(output[:, channel], n=16_384))
        assert spectrum.argmax() * rate / 16_384 == pytest.approx(frequency * ratio, abs=50)
    assert detect_active_audio_ranges(target, threshold_dbfs=-60, min_quiet_ms=0, padding_ms=0) == [
        (.01, .03 if semitones < 0 else .02), (.07, .09 if semitones < 0 else .08),
    ]


@pytest.mark.parametrize(("semitones", "ratio"), [(-7, 2 ** (-7 / 12)), (7, 2 ** (7 / 12))])
def test_decaying_attack_and_sustained_tone_share_a_fixed_timeline(tmp_path, semitones, ratio):
    rate = 48_000
    samples = np.zeros(rate // 2, dtype="float32")
    attack_onset = 2_400
    time = np.arange(576) / rate
    # A damped strike with two partials and a separate sustained tonal tail.
    samples[attack_onset:attack_onset + len(time)] = (
        (.6 * np.sin(2 * np.pi * 1250 * time) + .3 * np.sin(2 * np.pi * 3100 * time)) * np.exp(-time * 250)
    )
    time = np.arange(rate // 4) / rate
    samples[9_600:9_600 + len(time)] = .2 * np.sin(2 * np.pi * 480 * time)
    source, target = _paths(tmp_path, samples, rate)

    pitch_shift_wav(source, target, semitones)
    output, output_rate = sf.read(target, dtype="float32")
    assert (output.shape, output_rate) == (samples.shape, rate)
    active = np.flatnonzero(np.abs(output[:rate // 8]) > .04)
    assert active[0] == pytest.approx(attack_onset, abs=rate * .002)
    assert active[-1] < attack_onset + rate * .022
    assert _peak_hz(output[12_000:19_200], rate) == pytest.approx(480 * ratio, abs=4)


@pytest.mark.parametrize(("semitones", "expected"), [(-12, 200), (3.5, 489.62), (12, 800)])
def test_shifts_frequency_without_changing_clip_duration_or_reversing_again(tmp_path, semitones, expected):
    rate = 44_100
    frames = 2 * rate + 137
    time = np.arange(frames) / rate
    left = .5 * np.sin(2 * np.pi * 400 * time) * ((time >= 1.2) & (time < 1.85))
    right = .3 * np.sin(2 * np.pi * 600 * time) * ((time >= .18) & (time < .8))
    source, target = _paths(tmp_path, np.column_stack((left, right))[::-1], rate)
    before, modified = source.read_bytes(), source.stat().st_mtime_ns

    assert pitch_shift_wav(source, target, semitones) == target

    with sf.SoundFile(target) as output:
        assert (output.frames, output.samplerate, output.channels, output.subtype) == (frames, rate, 2, "FLOAT")
        samples = output.read(dtype="float32", always_2d=True)
    early = samples[int(.35 * rate):int(.65 * rate)]
    late = samples[int(1.4 * rate):int(1.7 * rate)]
    assert np.std(early[:, 0]) > .2
    assert np.std(late[:, 1]) > .1
    assert np.max(np.abs(early[:, 1])) < .01
    assert np.max(np.abs(late[:, 0])) < .01
    assert _peak_hz(early[:, 0], rate) == pytest.approx(expected, abs=4)
    assert _peak_hz(late[:, 1], rate) == pytest.approx(expected * 1.5, abs=4)
    assert source.read_bytes() == before
    assert source.stat().st_mtime_ns == modified


@pytest.mark.parametrize("semitones", [-12, 12])
def test_short_surround_wavex_preserves_channel_order_and_audio(tmp_path, semitones):
    rate = 48_000
    time = np.arange(4_800) / rate
    frequencies = np.arange(400, 1_000, 100)
    samples = .2 * np.sin(2 * np.pi * time[:, None] * frequencies)
    source, target = _paths(tmp_path, samples, rate, format="WAVEX")
    pitch_shift_wav(source, target, semitones)

    shifted, output_rate = sf.read(target, dtype="float32")
    assert (shifted.shape, output_rate) == (samples.shape, rate)
    central = shifted[960:3_840]
    assert np.all(np.std(central, axis=0) > .1)
    assert [_peak_hz(channel, rate) for channel in central.T] == pytest.approx(
        frequencies * (2 if semitones > 0 else .5), abs=10
    )


def test_zero_pitch_copies_valid_float_wav_without_ffmpeg(tmp_path, monkeypatch):
    samples = np.linspace(-1.1, 1.1, 49, dtype="float32")
    source, target = _paths(tmp_path, samples)
    monkeypatch.setattr(pitch_shift, "resolve_ffmpeg", lambda: None)
    assert pitch_shift.pitch_shift_wav(source, target, 0) == target
    assert not target.samefile(source)
    assert target.read_bytes() == source.read_bytes()


@pytest.mark.parametrize("semitones", [np.nan, np.inf, -np.inf, True, "4", -12.01, 12.01])
def test_invalid_pitch_is_rejected(tmp_path, semitones):
    source, target = _paths(tmp_path, np.zeros(48_000))
    with pytest.raises(ValueError, match="semitones"):
        pitch_shift_wav(source, target, semitones)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("bad_sample", [np.nan, np.inf])
@pytest.mark.parametrize("semitones", [0, 4])
def test_nonfinite_float_samples_are_rejected(tmp_path, bad_sample, semitones):
    samples = np.zeros(144_000, dtype="float32")
    samples[-2] = bad_sample
    source, target = _paths(tmp_path, samples)
    with pytest.raises(ValueError, match="finite"):
        pitch_shift_wav(source, target, semitones)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize(("format", "subtype"), [("WAV", "PCM_16"), ("WAV", "DOUBLE"), ("AIFF", "FLOAT")])
def test_only_float32_wav_is_supported(tmp_path, format, subtype):
    source, target = _paths(tmp_path, np.zeros(48_000), format=format, subtype=subtype)
    with pytest.raises(ValueError, match="float32 WAV"):
        pitch_shift_wav(source, target, 4)
    assert not target.exists()


@pytest.mark.parametrize(("frames", "rate", "channels", "message"), [
    (0, 48_000, 1, "empty"), (4_799, 48_000, 1, "100 ms"),
    (192_001, 192_001, 1, "sample rate"), (48_000, 48_000, 9, "channel"),
])
def test_rejects_unsupported_clip_dimensions(tmp_path, frames, rate, channels, message):
    source, target = _paths(tmp_path, np.zeros((frames, channels)), rate)
    with pytest.raises(ValueError, match=message):
        pitch_shift_wav(source, target, 4)
    assert not target.exists()


def test_same_path_and_existing_target_are_not_modified(tmp_path):
    source, target = _paths(tmp_path, np.zeros(48_000))
    before = source.read_bytes()
    target.hardlink_to(source)
    with pytest.raises(FileExistsError):
        pitch_shift_wav(source, target, 4)
    with pytest.raises(FileExistsError):
        pitch_shift_wav(source, source, 4)
    assert target.samefile(source)
    assert source.read_bytes() == before


def test_missing_ffmpeg_does_not_copy_unshifted_audio(tmp_path, monkeypatch):
    source, target = _paths(tmp_path, np.zeros(48_000))
    monkeypatch.setattr(pitch_shift, "resolve_ffmpeg", lambda: None)
    with pytest.raises(FileNotFoundError, match="FFmpeg"):
        pitch_shift.pitch_shift_wav(source, target, 4)
    assert list(tmp_path.iterdir()) == [source]


def test_ffmpeg_placeholder_is_rejected_before_process_launch(tmp_path, monkeypatch):
    source, target = _paths(tmp_path, np.zeros(48_000))
    placeholder = tmp_path / "ffmpeg.exe"
    placeholder.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:000\nsize 1\n")

    def forbidden_launch(*args, **kwargs):
        pytest.fail("Tried to launch an FFmpeg placeholder")

    monkeypatch.setattr(subprocess, "Popen", forbidden_launch)
    with pytest.raises(FileNotFoundError, match="FFmpeg.*placeholder"):
        pitch_shift_wav(source, target, 4, ffmpeg=placeholder)
    assert set(tmp_path.iterdir()) == {source, placeholder}


def test_process_success_without_output_is_reported_and_private_directory_is_removed(tmp_path):
    source, target = _paths(tmp_path, np.zeros(48_000))
    with pytest.raises(RuntimeError, match="FFmpeg pitch shift failed"):
        pitch_shift_wav(source, target, 4, ffmpeg=sys.executable)
    assert list(tmp_path.iterdir()) == [source]


def test_ffmpeg_exit_error_surfaces_diagnostics_and_removes_partial(tmp_path, monkeypatch):
    source, target = _paths(tmp_path, np.zeros(48_000))

    def fail_render(command):
        Path(command[-1]).write_bytes(b"partial render")
        raise subprocess.CalledProcessError(1, command, stderr=b"No such filter: atempo")

    monkeypatch.setattr(pitch_shift, "run_ffmpeg", fail_render)
    with pytest.raises(RuntimeError, match="No such filter: atempo"):
        pitch_shift_wav(source, target, 4)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("bad_output", ["short", "nonfinite"])
def test_invalid_ffmpeg_output_is_not_published(tmp_path, monkeypatch, bad_output):
    source, target = _paths(tmp_path, np.zeros(48_000))

    def invalid_render(command):
        samples = np.zeros(47_999 if bad_output == "short" else 48_000)
        if bad_output == "nonfinite":
            samples[-1] = np.inf
        sf.write(command[-1], samples, 48_000, subtype="FLOAT")

    monkeypatch.setattr(pitch_shift, "run_ffmpeg", invalid_render)
    with pytest.raises(ValueError, match="frame count" if bad_output == "short" else "finite"):
        pitch_shift_wav(source, target, 4)
    assert list(tmp_path.iterdir()) == [source]


def test_fail_closed_if_a_non_silent_channel_is_lost(tmp_path, monkeypatch):
    time = np.arange(4_800) / 48_000
    samples = np.column_stack((.1 * np.sin(2 * np.pi * 500 * time), .001 * np.sin(2 * np.pi * 1500 * time)))
    source, target = _paths(tmp_path, samples)

    def drop_right(command):
        sf.write(command[-1], np.column_stack((samples[:, 0], np.zeros(len(samples)))), 48_000, subtype="FLOAT")

    monkeypatch.setattr(pitch_shift, "run_ffmpeg", drop_right)
    with pytest.raises(ValueError, match="suppressed a non-silent source channel"):
        pitch_shift_wav(source, target, -12)
    assert list(tmp_path.iterdir()) == [source]


def test_nonzero_pitch_below_backend_resolution_is_not_silently_copied(tmp_path):
    source, target = _paths(tmp_path, np.zeros(48_000))
    with pytest.raises(ValueError, match="resolution"):
        pitch_shift_wav(source, target, 0.00001)
    assert list(tmp_path.iterdir()) == [source]


def test_cancellation_during_ffmpeg_removes_private_output(tmp_path, monkeypatch):
    source, target = _paths(tmp_path, np.zeros(48_000))
    context = RequestContext()
    children = []
    popen = subprocess.Popen

    def start_child(command, **kwargs):
        Path(command[-1]).write_bytes(b"partial render")
        child = popen([sys.executable, "-B", "-c", "import time; time.sleep(60)"], **kwargs)
        children.append(child)
        context.cancel()
        return child

    monkeypatch.setattr(subprocess, "Popen", start_child)
    with request_context(context), pytest.raises(RequestCancelled):
        pitch_shift_wav(source, target, 4)
    assert len(children) == 1 and children[0].poll() is not None
    assert list(tmp_path.iterdir()) == [source]


def test_render_does_not_commit_caller_request(tmp_path):
    context = RequestContext()
    source, target = _paths(tmp_path, np.zeros(48_000))
    with request_context(context):
        pitch_shift_wav(source, target, 4)
        assert context.cancel() != "committed"

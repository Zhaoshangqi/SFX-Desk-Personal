import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio_clips, preview_cancellation, waveform_preview
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_preview_staging import preview_case


def test_waveform_phase_does_not_wait_for_playback_decoder(preview_case, monkeypatch):
    service, source, samples = preview_case
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", lambda command: pytest.fail("Waveform waited for playback conversion"))
    result = service.preview(1, phase="waveform")
    assert result["path"] == "" and result["fileId"] == 1
    assert result["channels"] == 4 and result["duration"] == len(samples) / 44100
    block = (len(samples) + 599) // 600
    expected = np.array([np.max(np.abs(samples[start:start + block]), axis=0) for start in range(0, len(samples), block)]).T
    np.testing.assert_array_equal(result["channelPeaks"], expected)
    assert not list(service.data_root.rglob("*.wav"))


def test_complete_phase_reuses_peaks_and_requires_matching_source(preview_case, monkeypatch):
    service, source, samples = preview_case
    waveform = service.preview(1, phase="waveform")
    original = sf.SoundFile

    def reject_second_source_decode(path, *args, **kwargs):
        assert Path(path) != source, "Playback must reuse already computed peaks"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(sf, "SoundFile", reject_second_source_decode)
    complete = service.preview(1, source_identity=waveform["sourceIdentity"])
    assert complete["path"] and Path(complete["path"]).is_file()
    assert {**complete, "path": ""} == waveform
    assert service.preview(1, phase="waveform") == complete


def test_changed_source_between_phases_refuses_stale_waveform(preview_case):
    service, source, samples = preview_case
    waveform = service.preview(1, phase="waveform")
    original = source.read_bytes()
    try:
        source.write_bytes(original + b"changed")
        with pytest.raises(ValueError, match="Source changed|源文件"):
            service.preview(1, source_identity=waveform["sourceIdentity"])
        assert not list(service.data_root.rglob("*.wav"))
    finally:
        source.write_bytes(original)


@pytest.mark.parametrize("field,value", [("channels", 0), ("channelPeaks", [[]]), ("duration", float("nan")), ("fileId", 99), ("peaks", [-1])])
def test_corrupt_waveform_cache_is_rebuilt(preview_case, field, value):
    service, source, samples = preview_case
    expected = service.preview(1, phase="waveform")
    cache = next(service.data_root.rglob("*.wave-v1.json"))
    result = json.loads(cache.read_text(encoding="utf8"))
    result["result"][field] = value
    cache.write_text(json.dumps(result), encoding="utf8")
    assert service.preview(1, phase="waveform") == expected


def test_cancelled_waveform_does_not_publish_partial(preview_case, monkeypatch):
    service, source, samples = preview_case
    context = RequestContext()
    original = sf.SoundFile.blocks

    def cancelled_blocks(audio, *args, **kwargs):
        for block in original(audio, *args, **kwargs):
            context.cancel()
            yield block

    monkeypatch.setattr(sf.SoundFile, "blocks", cancelled_blocks)
    with request_context(context), pytest.raises(RequestCancelled):
        service.preview(1, phase="waveform")
    assert not list(service.data_root.rglob("*.json"))
    assert not list(service.data_root.rglob("*.partial*"))


def test_unsupported_waveform_codec_falls_back_to_complete_preview(preview_case, monkeypatch):
    service, source, samples = preview_case
    original = sf.SoundFile

    def unsupported(path, *args, **kwargs):
        if Path(path) == source:
            raise RuntimeError("codec needs ffmpeg")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(sf, "SoundFile", unsupported)
    result = service.preview(1, phase="waveform")
    assert result["path"] and result["channels"] == 4
    assert not list(service.data_root.rglob("*.partial*"))


@pytest.mark.parametrize("phase", ["other", None, False, 1])
def test_preview_rejects_unknown_phase(preview_case, phase):
    with pytest.raises(ValueError, match="phase"):
        preview_case[0].preview(1, phase=phase)


@pytest.mark.parametrize("phase", ["waveform", "complete"])
@pytest.mark.parametrize("warm", [False, True])
def test_bound_identity_is_checked_before_helper_cache_commit(preview_case, tmp_path, monkeypatch, phase, warm):
    service, source, samples = preview_case
    replacement = tmp_path / "other-source.wav"
    sf.write(replacement, np.full((480, 4), 0.375, dtype=np.float32), 48000, subtype="FLOAT")
    expected = audio_clips.source_identity(source)
    if warm:
        monkeypatch.setattr(service, "file_path", lambda file_id: replacement)
        service.preview(1, phase=phase)
    directory = service.data_root / "cache/previews"
    before = {path: path.read_bytes() for path in directory.glob("*")}
    resolutions = iter([source, replacement])
    monkeypatch.setattr(service, "file_path", lambda file_id: next(resolutions, replacement))
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", lambda command: pytest.fail("Mismatched request decoded audio"))
    context = RequestContext()
    context.start()
    with request_context(context), pytest.raises(ValueError, match="Source changed"):
        service.preview(1, phase=phase, source_identity=expected)
    assert not context.committed
    assert not service.preview_lock.locked()
    assert {path: path.read_bytes() for path in directory.glob("*")} == before


def test_unsupported_codec_fallback_keeps_captured_waveform_identity(preview_case, tmp_path, monkeypatch):
    service, source, samples = preview_case
    replacement = tmp_path / "fallback-replacement.wav"
    sf.write(replacement, np.zeros((480, 4)), 48000, subtype="FLOAT")
    resolutions = iter([source, replacement])
    monkeypatch.setattr(service, "file_path", lambda file_id: next(resolutions, replacement))
    monkeypatch.setattr(sf, "SoundFile", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("unsupported codec")))
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", lambda command: pytest.fail("Fallback lost source identity"))
    context = RequestContext()
    context.start()
    with request_context(context), pytest.raises(ValueError, match="Source changed"):
        service.preview(1, phase="waveform")
    assert not context.committed
    assert not list((service.data_root / "cache/previews").glob("*"))


@pytest.mark.parametrize("frames,channels,frame_limit,byte_limit", [
    (1, 1, 7, 1024),
    (599, 2, 31, 128),
    (600, 4, 31, 128),
    (601, 1, 31, 128),
    (1201, 4, 7, 128),
    (4099, 16, 31, 512),
    (66001, 2, 4096, 32768),
])
def test_fixed_reads_preserve_original_peak_bins_exactly(tmp_path, monkeypatch, frames, channels, frame_limit, byte_limit):
    samples = np.random.default_rng(9).uniform(-0.9, 0.9, (frames, channels)).astype(np.float32)
    samples[0, 0] = -1
    samples[-1, -1] = 1
    source = tmp_path / "streaming-parity.wav"
    sf.write(source, samples, 48000, subtype="FLOAT")
    monkeypatch.setattr(waveform_preview, "READ_BLOCK_FRAMES", frame_limit)
    monkeypatch.setattr(waveform_preview, "READ_BLOCK_BYTES", byte_limit)
    original_blocks = sf.SoundFile.blocks
    requests = []

    def bounded_blocks(audio, blocksize, **kwargs):
        requests.append(blocksize)
        assert blocksize <= frame_limit
        assert blocksize * audio.channels * 4 <= byte_limit
        yield from original_blocks(audio, blocksize=blocksize, **kwargs)

    monkeypatch.setattr(sf.SoundFile, "blocks", bounded_blocks)
    with sf.SoundFile(source) as audio:
        result = waveform_preview.extract_waveform(audio)
    bin_frames = (frames + 599) // 600
    expected = np.asarray([np.max(np.abs(samples[start:start + bin_frames]), axis=0)
                           for start in range(0, frames, bin_frames)], dtype=np.float32)
    assert requests
    assert result["duration"] == frames / 48000
    assert result["sampleRate"] == 48000 and result["channels"] == channels
    np.testing.assert_array_equal(result["peaks"], np.max(expected, axis=1))
    np.testing.assert_array_equal(result["channelPeaks"], expected.T)
    assert np.asarray(result["channelPeaks"], dtype=np.float32).tobytes() == expected.T.tobytes()


def test_streaming_checks_cancellation_before_next_decoder_read(monkeypatch):
    context = RequestContext()
    context.start()
    reads = []
    monkeypatch.setattr(waveform_preview, "READ_BLOCK_FRAMES", 4)
    original_max = np.max

    class CountingAudio:
        frames = 600
        samplerate = 48000
        channels = 1

        def blocks(self, blocksize, **kwargs):
            for start in range(0, self.frames, blocksize):
                reads.append(start)
                yield np.ones((min(blocksize, self.frames - start), 1), dtype=np.float32)

    def cancel_after_reduction(*args, **kwargs):
        value = original_max(*args, **kwargs)
        context.cancel()
        return value

    monkeypatch.setattr(waveform_preview.np, "max", cancel_after_reduction)
    with request_context(context), pytest.raises(RequestCancelled):
        waveform_preview.extract_waveform(CountingAudio())
    assert len(reads) == 1

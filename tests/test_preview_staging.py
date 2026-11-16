import ctypes
import hashlib
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import desktop_service, preview_cancellation
from sfx_model_kit.audio_clips import source_identity


@pytest.fixture
def preview_case(tmp_path, monkeypatch):
    if os.name == "nt":
        assert tmp_path.drive.upper() == "E:"
    source = tmp_path / "source.wav"
    samples = np.zeros((44099, 4), dtype=np.float32)
    for channel in range(4):
        samples[100 + channel * 5000, channel] = (-1) ** channel * (channel + 1) / 10
    sf.write(source, samples, 44100, subtype="FLOAT")
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    instance = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    instance.data_root = tmp_path / "profile"
    instance.preview_lock = threading.Lock()
    monkeypatch.setattr(instance, "file_path", lambda file_id: source)
    yield instance, source, samples
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash


@pytest.fixture
def remote_drive(monkeypatch):
    if os.name != "nt":
        pytest.skip("Mapped-drive detection is Windows-specific")
    monkeypatch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda root: 4)


@pytest.mark.parametrize("path,drive_type,expected", [
    (r"E:\fixture.wav", 3, False),
    (r"\\?\E:\fixture.wav", 3, False),
    (r"Z:\fixture.wav", 4, True),
    (r"\\server\share\fixture.wav", 4, True),
    (r"\\?\UNC\server\share\fixture.wav", 4, True),
])
def test_network_detection_preserves_extended_local_paths(monkeypatch, path, drive_type, expected):
    from sfx_model_kit import preview_staging

    if os.name != "nt":
        pytest.skip("Windows path detection")
    monkeypatch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda root: drive_type)
    assert preview_staging.is_network_source(Path(path)) is expected


def test_network_preview_decodes_one_private_byte_exact_local_snapshot(preview_case, remote_drive, monkeypatch):
    instance, source, samples = preview_case
    original_run = preview_cancellation.run_ffmpeg
    inputs = []

    def inspect_decoder(command):
        decoder_source = Path(command[command.index("-i") + 1])
        assert decoder_source != source, "Network source must be staged before FFmpeg decodes it"
        assert decoder_source.is_relative_to(instance.data_root)
        assert decoder_source.suffix == source.suffix
        assert decoder_source.read_bytes() == source.read_bytes()
        inputs.append(decoder_source)
        return original_run(command)

    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", inspect_decoder)
    result = instance.preview(1)
    assert len(inputs) == 1 and not inputs[0].exists()
    assert result["sourceIdentity"] == source_identity(source)
    assert (result["channels"], result["sampleRate"], result["duration"]) == (4, 44100, len(samples) / 44100)
    block_size = (len(samples) + 599) // 600
    expected = np.array([np.max(np.abs(samples[start:start + block_size]), axis=0)
                         for start in range(0, len(samples), block_size)]).T
    np.testing.assert_array_equal(result["channelPeaks"], expected)
    np.testing.assert_array_equal(result["peaks"], np.max(expected, axis=0))
    assert sf.info(result["path"]).channels == 2
    assert sf.info(result["path"]).samplerate == 48000
    assert len(list((instance.data_root / "cache/previews").iterdir())) == 2

    def forbidden_decode(command):
        pytest.fail("Repeat preview must not decode or stage again")

    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", forbidden_decode)
    assert instance.preview(1) == result


@pytest.mark.parametrize("bypass", ["local", "size", "space"])
def test_staging_bypasses_local_large_or_low_space_sources(preview_case, monkeypatch, bypass):
    from sfx_model_kit import preview_staging

    instance, source, samples = preview_case
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: bypass != "local")
    if bypass == "size":
        monkeypatch.setattr(preview_staging, "MAX_STAGING_BYTES", 1)
    if bypass == "space":
        monkeypatch.setattr(preview_staging.shutil, "disk_usage", lambda path: SimpleNamespace(free=0))
    original_run = preview_cancellation.run_ffmpeg

    def inspect_decoder(command):
        assert Path(command[command.index("-i") + 1]) == source
        return original_run(command)

    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", inspect_decoder)
    result = instance.preview(1)
    assert result["channels"] == 4
    assert len(list((instance.data_root / "cache/previews").iterdir())) == 2


@pytest.mark.parametrize("size,stages", [
    (64 * 1024 * 1024 - 1, True),
    (64 * 1024 * 1024, True),
    (64 * 1024 * 1024 + 1, False),
    (90_333_092, False),
])
def test_network_staging_64_mib_boundary_without_large_io(preview_case, monkeypatch, tmp_path, size, stages):
    from sfx_model_kit import preview_staging

    instance, source, samples = preview_case
    original_stat = Path.stat
    original_open = Path.open

    def declared_size(path, *args, **kwargs):
        return SimpleNamespace(st_size=size) if path == source else original_stat(path, *args, **kwargs)

    def detect_source_read(path, *args, **kwargs):
        if path == source:
            raise RuntimeError("staging source read selected")
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(preview_staging, "is_network_source", lambda path: True)
        patch.setattr(preview_staging.shutil, "disk_usage", lambda path: SimpleNamespace(free=1024 ** 3))
        patch.setattr(Path, "stat", declared_size)
        patch.setattr(Path, "open", detect_source_read)
        if stages:
            with pytest.raises(RuntimeError, match="staging source read selected"):
                preview_staging.stage_preview_source(source, tmp_path / "snapshot.wav")
        else:
            assert preview_staging.stage_preview_source(source, tmp_path / "snapshot.wav") == source


@pytest.mark.parametrize("failure", ["cancel", "read", "write", "short", "grown", "close"])
def test_failed_staging_cleans_only_owned_partial_before_decode(preview_case, monkeypatch, failure):
    from sfx_model_kit import preview_staging, request_context

    instance, source, samples = preview_case
    cache = instance.data_root / "cache/previews"
    cache.mkdir(parents=True)
    foreign = cache / "another-request.input.partial.wav"
    foreign.write_bytes(b"another request")
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: True)
    monkeypatch.setattr(preview_staging, "COPY_BLOCK_BYTES", 1024)
    original_open = Path.open
    reads = []
    context = request_context.RequestContext()
    context.start()

    class InjectedIO:
        def __init__(self, stream, path):
            self.stream = stream
            self.path = path

        def read(self, size):
            assert size <= 1024
            reads.append(size)
            if failure == "read":
                raise OSError("read failed")
            if failure == "short":
                return b""
            if failure == "grown" and size == 1:
                return b"x"
            block = self.stream.read(size)
            if failure == "cancel":
                context.cancel()
            return block

        def write(self, block):
            if failure == "write":
                raise OSError("write failed")
            return self.stream.write(block)

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            result = self.stream.__exit__(*args)
            if failure == "close" and self.path == source:
                raise OSError("close failed")
            return result

    def injected_open(path, *args, **kwargs):
        stream = original_open(path, *args, **kwargs)
        return InjectedIO(stream, path) if path == source or ".input.partial" in path.name else stream

    def forbidden_decode(command):
        pytest.fail("Failed or cancelled staging must not start FFmpeg")

    error = request_context.RequestCancelled if failure == "cancel" else ValueError if failure in ("short", "grown") else OSError
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", injected_open)
        patch.setattr(preview_cancellation, "run_ffmpeg", forbidden_decode)
        with request_context.request_context(context), pytest.raises(error):
            instance.preview(1)
    context.finish()
    assert reads
    if failure in ("cancel", "read", "write", "short"):
        assert len(reads) == 1
    assert list(cache.iterdir()) == [foreign]
    assert foreign.read_bytes() == b"another request"
    assert not instance.preview_lock.locked()


def test_staged_source_change_is_rejected_before_cache_publication(preview_case, monkeypatch):
    from sfx_model_kit import audio_clips, preview_staging

    instance, source, samples = preview_case
    identities = iter([source_identity(source), "source changed"])
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: True)
    monkeypatch.setattr(audio_clips, "source_identity", lambda path: next(identities))
    with pytest.raises(ValueError, match="源文件"):
        instance.preview(1)
    assert list((instance.data_root / "cache/previews").iterdir()) == []


def test_staged_fallback_preserves_source_stream_and_channels(preview_case, monkeypatch):
    from sfx_model_kit import preview_staging

    instance, source, samples = preview_case
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: True)
    original_open = sf.SoundFile
    original_run = preview_cancellation.run_ffmpeg
    inputs = []

    def fallback_only(path, *args, **kwargs):
        if ".input.partial" in Path(path).name:
            raise RuntimeError("Source codec requires FFmpeg")
        return original_open(path, *args, **kwargs)

    def inspect_decoder(command):
        inputs.append(Path(command[command.index("-i") + 1]))
        assert command[command.index("-map") + 1] == "0:a:0"
        return original_run(command)

    monkeypatch.setattr(sf, "SoundFile", fallback_only)
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", inspect_decoder)
    result = instance.preview(1)
    assert len(inputs) == 2 and inputs[0] == inputs[1] and inputs[0] != source
    assert result["channels"] == 4 and result["sampleRate"] == 44100
    np.testing.assert_array_equal(np.max(result["channelPeaks"], axis=1), np.max(np.abs(samples), axis=0))
    assert len(list((instance.data_root / "cache/previews").iterdir())) == 2


def test_staging_never_overwrites_or_removes_an_existing_destination(preview_case, monkeypatch, tmp_path):
    from sfx_model_kit import preview_staging

    instance, source, samples = preview_case
    destination = tmp_path / "existing.wav"
    destination.write_bytes(b"existing output")
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: True)
    with pytest.raises(FileExistsError):
        preview_staging.stage_preview_source(source, destination)
    assert destination.read_bytes() == b"existing output"


def test_network_cache_hit_never_opens_audio_or_stages(preview_case, monkeypatch):
    from sfx_model_kit import preview_staging

    instance, source, samples = preview_case
    monkeypatch.setattr(preview_staging, "is_network_source", lambda path: True)
    expected = instance.preview(1)
    original_open = Path.open

    def metadata_only(path, *args, **kwargs):
        assert path.suffix == ".json", "Cache hit must only read metadata, not source or proxy audio"
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", metadata_only)
        assert instance.preview(1) == expected

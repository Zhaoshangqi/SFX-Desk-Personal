import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit import audio, runtime


def child_process(monkeypatch, script):
    original = subprocess.Popen
    children = []

    def start(command, **kwargs):
        child = original([sys.executable, "-c", script], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(audio.subprocess, "Popen", start)
    return children


def test_cancel_decode_reaps_child_and_preserves_exception(monkeypatch):
    children = child_process(monkeypatch, "import time; time.sleep(30)")
    cancellation = RuntimeError("cancel this scan")
    started = time.monotonic()

    def check():
        if children:
            raise cancellation

    with pytest.raises(RuntimeError) as caught:
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"), check_cancel=check)
    assert caught.value is cancellation
    assert time.monotonic() - started < 3
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout.closed and children[0].stderr.closed


def test_decode_timeout_reaps_child(monkeypatch):
    children = child_process(monkeypatch, "import time; time.sleep(30)")
    with pytest.raises(RuntimeError, match="timed out"):
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"), timeout=0.15)
    assert children[0].poll() is not None


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_decode_output_budget_is_explicit_failure(monkeypatch, stream):
    children = child_process(monkeypatch, f"import sys; sys.{stream}.buffer.write(b'x' * 300000); sys.{stream}.flush()")
    with pytest.raises(RuntimeError, match="limit"):
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"), max_output_bytes=4096)
    assert children[0].poll() is not None


def test_decode_keeps_every_sample(monkeypatch):
    child_process(monkeypatch, "import sys, struct; sys.stdout.buffer.write(struct.pack('<500000f', *range(500000)))")
    waveform, rate = audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"))
    np.testing.assert_array_equal(waveform, np.arange(500000, dtype=np.float32))
    assert rate == 48000


def test_decode_incomplete_sample_is_not_dropped(monkeypatch):
    child_process(monkeypatch, "import sys; sys.stdout.buffer.write(b'12345')")
    with pytest.raises(ValueError, match="sample"):
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"))


def test_runtime_passes_existing_background_checkpoint(monkeypatch):
    instance = object.__new__(runtime.ClapRuntime)
    checkpoint = lambda: None
    instance.background_checkpoint = checkpoint
    observed = []

    def load(path, *, check_cancel=None):
        observed.append(check_cancel)
        return np.ones(5, dtype=np.float32), 48000

    monkeypatch.setattr(runtime, "load_audio_mono", load)
    monkeypatch.setattr(instance, "embed_waveform", lambda *args, **kwargs: "embedding")
    assert instance.embed_audio("synthetic.aac") == "embedding"
    assert observed == [checkpoint]


def test_soundfile_fallback_passes_cancellation(monkeypatch):
    cancellation = RuntimeError("cancel")

    def check():
        raise cancellation

    monkeypatch.setattr(audio.sf, "read", lambda *args, **kwargs: pytest.fail("must check before reading"))
    with pytest.raises(RuntimeError) as caught:
        audio.load_audio_mono("synthetic.aac", check_cancel=check)
    assert caught.value is cancellation


def test_soundfile_failure_reaches_cancellable_child(monkeypatch):
    children = child_process(monkeypatch, "import time; time.sleep(30)")
    cancellation = RuntimeError("cancel fallback")

    def unavailable(*args, **kwargs):
        raise RuntimeError("unsupported codec")

    def check():
        if children:
            raise cancellation

    monkeypatch.setattr(audio.sf, "read", unavailable)
    monkeypatch.setattr(audio, "resolve_ffmpeg", lambda: Path("ffmpeg"))
    with pytest.raises(RuntimeError) as caught:
        audio.load_audio_mono("synthetic.aac", check_cancel=check)
    assert caught.value is cancellation
    assert children[0].poll() is not None


def test_failed_decode_never_returns_partial_samples(monkeypatch):
    children = child_process(monkeypatch, "import sys; sys.stdout.buffer.write(b'1234'); sys.stderr.write('broken input'); sys.exit(7)")
    with pytest.raises(RuntimeError, match="broken input"):
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"))
    assert children[0].poll() == 7


def test_decoder_errors_with_zero_exit_do_not_silently_drop_samples(monkeypatch):
    child_process(monkeypatch, "import sys; sys.stdout.buffer.write(b'1234'); sys.stderr.write('Error while decoding stream')")
    with pytest.raises(RuntimeError, match="Error while decoding"):
        audio.load_audio_with_ffmpeg("unused.aac", Path("ffmpeg"))


def test_runtime_uses_nonblocking_decode_checkpoint(monkeypatch):
    instance = object.__new__(runtime.ClapRuntime)
    instance.background_checkpoint = lambda: pytest.fail("search-priority wait is not a decode checkpoint")
    instance.audio_check_cancel = lambda: None
    observed = []

    def load(path, *, check_cancel=None):
        observed.append(check_cancel)
        check_cancel()
        return np.ones(5, dtype=np.float32), 48000

    monkeypatch.setattr(runtime, "load_audio_mono", load)
    monkeypatch.setattr(instance, "embed_waveform", lambda *args, **kwargs: "embedding")
    assert instance.embed_audio("synthetic.aac") == "embedding"
    assert observed == [instance.audio_check_cancel]

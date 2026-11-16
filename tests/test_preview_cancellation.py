from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio_clips, desktop_service


@pytest.fixture
def preview_source(tmp_path, monkeypatch):
    if os.name == "nt":
        assert tmp_path.drive.upper() == "E:"
    source = tmp_path / "synthetic.wav"
    sf.write(source, np.linspace(-0.2, 0.2, 4800), 48000, subtype="PCM_24")
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    instance = desktop_service.DesktopService.__new__(desktop_service.DesktopService)
    instance.data_root = tmp_path / "data"
    instance.data_root.mkdir()
    instance.preview_lock = threading.Lock()
    monkeypatch.setattr(instance, "file_path", lambda file_id: source)
    ffmpeg = Path(__file__).parents[1] / "models" / "tools" / "ffmpeg" / "ffmpeg.exe"
    assert ffmpeg.is_file(), "These isolated tests require the existing E-drive FFmpeg"
    monkeypatch.setattr(desktop_service, "resolve_ffmpeg", lambda: ffmpeg)
    yield instance, source
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash


def cache_files(instance):
    return sorted((instance.data_root / "cache" / "previews").glob("*"))


def test_source_identity_failure_does_not_publish_generated_audio(preview_source, monkeypatch):
    instance, source = preview_source
    identity = audio_clips.source_identity(source)
    identities = iter([identity, "changed-source"])
    monkeypatch.setattr(audio_clips, "source_identity", lambda path: next(identities))
    with pytest.raises(ValueError, match="源文件"):
        instance.preview(1)
    assert cache_files(instance) == []
    assert not instance.preview_lock.locked()


def test_peak_failure_does_not_publish_generated_audio(preview_source, monkeypatch):
    instance, source = preview_source

    def fail_blocks(*args, **kwargs):
        raise RuntimeError("peak read failed")

    monkeypatch.setattr(sf.SoundFile, "blocks", fail_blocks)
    with pytest.raises(RuntimeError, match="peak read failed"):
        instance.preview(1)
    assert cache_files(instance) == []
    assert not instance.preview_lock.locked()


def test_invalid_decoder_output_is_not_published_as_a_new_preview(preview_source, monkeypatch):
    from sfx_model_kit import preview_cancellation

    instance, source = preview_source
    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", lambda command: Path(command[-1]).write_bytes(b"invalid decoder output"))
    with pytest.raises(RuntimeError):
        instance.preview(1)
    assert cache_files(instance) == []


def test_full_resolution_fallback_cancellation_cleans_private_decode(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    original_open = sf.SoundFile
    original_blocks = sf.SoundFile.blocks

    def unsupported_source(path, *args, **kwargs):
        if Path(path) == source:
            raise RuntimeError("Source requires FFmpeg")
        return original_open(path, *args, **kwargs)

    def cancelling_blocks(audio, *args, **kwargs):
        for block in original_blocks(audio, *args, **kwargs):
            context.cancel()
            yield block

    monkeypatch.setattr(sf.SoundFile, "blocks", cancelling_blocks)
    monkeypatch.setattr(sf, "SoundFile", unsupported_source)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert cache_files(instance) == []
    assert not instance.preview_lock.locked()


@pytest.fixture
def context_api():
    from sfx_model_kit import request_context
    return request_context


@pytest.fixture
def context(context_api):
    context = context_api.RequestContext()
    context.start()
    yield context
    context.finish()


def test_cancelled_entry_does_not_read_source(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source

    def forbidden_path(file_id):
        pytest.fail("Cancelled preview resolved its source")

    monkeypatch.setattr(instance, "file_path", forbidden_path)
    assert context.cancel() == "requested"
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert cache_files(instance) == []


def test_shared_lock_wait_is_interruptible_without_releasing_other_owner(preview_source, context_api, context):
    instance, source = preview_source
    entered = threading.Event()

    def waiting_preview():
        with context_api.request_context(context):
            entered.set()
            return instance.preview(1)

    instance.preview_lock.acquire()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(waiting_preview)
        try:
            assert entered.wait(2)
            assert context.cancel() == "requested"
            with pytest.raises(context_api.RequestCancelled):
                future.result(timeout=2)
            assert instance.preview_lock.locked()
            assert cache_files(instance) == []
        finally:
            instance.preview_lock.release()


def test_cancellation_between_peak_blocks_cleans_only_owned_partials(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    cache = instance.data_root / "cache" / "previews"
    cache.mkdir(parents=True)
    foreign_partial = cache / (audio_clips.source_identity(source) + ".partial.wav")
    foreign_partial.write_bytes(b"other request output")
    original_blocks = sf.SoundFile.blocks
    read_blocks = []

    def cancelling_blocks(audio, *args, **kwargs):
        for block in original_blocks(audio, *args, **kwargs):
            read_blocks.append(len(block))
            context.cancel()
            yield block

    monkeypatch.setattr(sf.SoundFile, "blocks", cancelling_blocks)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert len(read_blocks) == 1
    assert cache_files(instance) == [foreign_partial]
    assert foreign_partial.read_bytes() == b"other request output"
    assert not instance.preview_lock.locked()


def test_cancel_before_metadata_publication_does_not_publish_audio(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    original_write = Path.write_text

    def cancel_after_write(path, *args, **kwargs):
        result = original_write(path, *args, **kwargs)
        if path.name.endswith(".partial.json"):
            assert context.cancel() == "requested"
        return result

    monkeypatch.setattr(Path, "write_text", cancel_after_write)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert cache_files(instance) == []


def test_commit_precedes_audio_and_metadata_publication(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    original_replace = Path.replace
    statuses = []

    def cancel_at_replace(path, target):
        statuses.append(context.cancel())
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", cancel_at_replace)
    with context_api.request_context(context):
        result = instance.preview(1)
    assert statuses == ["committed", "committed"]
    metadata = json.loads(Path(result["path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert metadata["result"] == result
    assert sf.info(result["path"]).samplerate == 48000
    assert sf.info(result["path"]).channels == 2
    assert len(cache_files(instance)) == 2


def test_cached_preview_commits_before_return_without_decoding(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    expected = instance.preview(1)

    def forbidden_decode(*args, **kwargs):
        pytest.fail("Cached preview decoded audio")

    monkeypatch.setattr(sf, "SoundFile", forbidden_decode)
    with context_api.request_context(context):
        assert instance.preview(1) == expected
        assert context.cancel() == "committed"


def test_cancellation_during_cache_read_preserves_existing_cache(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    instance.preview(1)
    before = {path: path.read_bytes() for path in cache_files(instance)}
    original_read = Path.read_text

    def cancelling_read(path, *args, **kwargs):
        result = original_read(path, *args, **kwargs)
        context.cancel()
        return result

    monkeypatch.setattr(Path, "read_text", cancelling_read)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert {path: path.read_bytes() for path in cache_files(instance)} == before


def test_cached_preview_revalidates_source_identity(preview_source, monkeypatch):
    instance, source = preview_source
    instance.preview(1)
    before = {path: path.read_bytes() for path in cache_files(instance)}
    identities = iter([audio_clips.source_identity(source), "changed-source"])
    monkeypatch.setattr(audio_clips, "source_identity", lambda path: next(identities))
    with pytest.raises(ValueError, match="源文件"):
        instance.preview(1)
    assert {path: path.read_bytes() for path in cache_files(instance)} == before


@pytest.fixture
def owned_decoder(tmp_path, monkeypatch):
    original_popen = subprocess.Popen
    children = []
    commands = []
    held_writers = []
    ready = tmp_path / "decoder.ready"

    def install(mode="sleep", hold_stderr_open=False):
        child_code = (
            "import os, pathlib, sys, time; "
            "pathlib.Path(sys.argv[1]).write_bytes(b'partial preview'); "
            "pathlib.Path(sys.argv[2]).write_text('ready'); "
        )
        if mode == "stderr":
            child_code += "\nfor block in range(256):\n os.write(2, b'error' * 2048)\n time.sleep(.001)\n"
        if mode == "failure":
            child_code += "os.write(2, b'bad decode' * 32768 + b'final-error-marker'); sys.exit(7)"
        elif mode == "flood":
            child_code += (
                "\nfor block in range(1024):\n os.write(2, b'noise' * 2048)\n"
                "pathlib.Path(sys.argv[2] + '.flooded').write_text('drained');\n"
                "time.sleep(30)"
            )
        else:
            child_code += "time.sleep(30)"

        def launch(command, *args, **kwargs):
            assert kwargs.get("creationflags", 0) == getattr(subprocess, "CREATE_NO_WINDOW", 0)
            commands.append(command)
            read_descriptor = None
            if hold_stderr_open:
                read_descriptor, write_descriptor = os.pipe()
                held_writers.append(write_descriptor)
                kwargs["stderr"] = write_descriptor
            try:
                child = original_popen(
                    [sys.executable, "-c", child_code, command[-1], str(ready)], *args, **kwargs,
                )
            except BaseException:
                if read_descriptor is not None:
                    os.close(read_descriptor)
                raise
            if read_descriptor is not None:
                child.stderr = os.fdopen(read_descriptor, "rb", buffering=0)
            children.append(child)
            return child

        monkeypatch.setattr(subprocess, "Popen", launch)
        return ready, children, commands

    def close_writers():
        while held_writers:
            os.close(held_writers.pop())

    install.close_writers = close_writers
    yield install
    close_writers()
    for child in children:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=3)


@pytest.mark.parametrize("mode,hold_stderr_open", [("sleep", False), ("stderr", False), ("stderr", True)])
def test_cancel_terminates_owned_decoder_and_removes_partial(preview_source, owned_decoder, context_api, context, mode, hold_stderr_open):
    instance, source = preview_source
    ready, children, commands = owned_decoder(mode, hold_stderr_open=hold_stderr_open)

    def running_preview():
        with context_api.request_context(context):
            return instance.preview(1)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(running_preview)
        try:
            deadline = time.monotonic() + 5
            while not ready.is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            assert ready.is_file()
            assert len(children) == 1
            assert children[0].poll() is None
            assert context.cancel() == "requested"
            with pytest.raises(context_api.RequestCancelled):
                future.result(timeout=3)
            assert children[0].poll() is not None
            assert children[0].stderr.closed
            assert cache_files(instance) == []
            assert not instance.preview_lock.locked()
        finally:
            owned_decoder.close_writers()
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)


def test_cancelled_waiter_does_not_cancel_background_decoder(preview_source, owned_decoder, context_api, context):
    instance, source = preview_source
    ready, children, commands = owned_decoder()

    def waiting_preview():
        with context_api.request_context(context):
            return instance.preview(1)

    with ThreadPoolExecutor(max_workers=2) as executor:
        background = executor.submit(instance.preview, 1)
        try:
            deadline = time.monotonic() + 5
            while not ready.is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            assert ready.is_file()
            waiter = executor.submit(waiting_preview)
            assert context.cancel() == "requested"
            with pytest.raises(context_api.RequestCancelled):
                waiter.result(timeout=2)
            assert len(children) == 1
            assert children[0].poll() is None
            assert instance.preview_lock.locked()
            assert not background.done()
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)
    assert cache_files(instance) == []


def test_decoder_timeout_reaps_child_and_preserves_source(preview_source, owned_decoder, monkeypatch):
    from sfx_model_kit import preview_cancellation
    instance, source = preview_source
    ready, children, commands = owned_decoder()
    monkeypatch.setattr(preview_cancellation, "DECODE_TIMEOUT_SECONDS", .2)
    with pytest.raises(subprocess.TimeoutExpired):
        instance.preview(1)
    assert len(children) == 1
    assert children[0].poll() is not None
    assert children[0].stderr.closed
    assert cache_files(instance) == []
    assert not instance.preview_lock.locked()


def test_noisy_failed_decoder_does_not_deadlock_or_publish(preview_source, owned_decoder):
    instance, source = preview_source
    ready, children, commands = owned_decoder("failure")
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(instance.preview, 1)
        try:
            with pytest.raises(subprocess.CalledProcessError) as failure:
                future.result(timeout=5)
            assert failure.value.returncode == 7
            expected_tail = (b"bad decode" * 32768 + b"final-error-marker")[-64 * 1024:]
            assert failure.value.stderr == expected_tail
            assert children[0].poll() == 7
            assert children[0].stderr.closed
            assert cache_files(instance) == []
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)


def test_cancellation_escalates_to_kill_after_bounded_terminate_wait(preview_source, owned_decoder, monkeypatch, context_api, context):
    instance, source = preview_source
    ready, children, commands = owned_decoder()
    terminations = []

    def running_preview():
        with context_api.request_context(context):
            return instance.preview(1)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(running_preview)
        try:
            deadline = time.monotonic() + 5
            while not ready.is_file() and time.monotonic() < deadline:
                time.sleep(.01)
            assert ready.is_file()
            child = children[0]
            original_kill = child.kill
            monkeypatch.setattr(child, "terminate", lambda: terminations.append("terminate"))

            def kill_child():
                terminations.append("kill")
                original_kill()

            monkeypatch.setattr(child, "kill", kill_child)
            context.cancel()
            with pytest.raises(context_api.RequestCancelled):
                future.result(timeout=3)
            assert terminations == ["terminate", "kill"]
            assert child.poll() is not None
            assert cache_files(instance) == []
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)


def test_peak_cancellation_keeps_preexisting_audio_cache(preview_source, monkeypatch, context_api, context):
    instance, source = preview_source
    previous = instance.preview(1)
    Path(previous["path"]).with_suffix(".json").unlink()
    before = {path: path.read_bytes() for path in cache_files(instance)}
    original_blocks = sf.SoundFile.blocks

    def cancelling_blocks(audio, *args, **kwargs):
        for block in original_blocks(audio, *args, **kwargs):
            context.cancel()
            yield block

    monkeypatch.setattr(sf.SoundFile, "blocks", cancelling_blocks)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert {path: path.read_bytes() for path in cache_files(instance)} == before


def test_metadata_write_failure_removes_both_private_outputs(preview_source, monkeypatch):
    instance, source = preview_source

    def broken_write(path, *args, **kwargs):
        path.write_bytes(b"partial metadata")
        raise OSError("metadata storage failed")

    monkeypatch.setattr(Path, "write_text", broken_write)
    with pytest.raises(OSError, match="metadata storage failed"):
        instance.preview(1)
    assert cache_files(instance) == []


def test_background_and_scheduled_preview_share_decoder_and_cache(preview_source, monkeypatch, context_api, context):
    from sfx_model_kit import preview_cancellation
    instance, source = preview_source
    entered = threading.Event()
    release = threading.Event()
    decoder_calls = []
    original_run = preview_cancellation.run_ffmpeg

    def blocked_decode(command):
        decoder_calls.append(command)
        entered.set()
        assert release.wait(5)
        return original_run(command)

    def scheduled_preview():
        with context_api.request_context(context):
            return instance.preview(1)

    monkeypatch.setattr(preview_cancellation, "run_ffmpeg", blocked_decode)
    with ThreadPoolExecutor(max_workers=2) as executor:
        background = executor.submit(instance.preview, 1)
        try:
            assert entered.wait(2)
            scheduled = executor.submit(scheduled_preview)
            with pytest.raises(FutureTimeout):
                scheduled.result(timeout=.1)
            assert len(decoder_calls) == 1
        finally:
            release.set()
        assert background.result(timeout=5) == scheduled.result(timeout=5)
    assert len(decoder_calls) == 1
    assert context.cancel() == "committed"
    assert len(cache_files(instance)) == 2


def test_exited_decoder_does_not_wait_for_another_stderr_writer(preview_source, owned_decoder, monkeypatch):
    from sfx_model_kit import preview_cancellation
    instance, source = preview_source
    ready, children, commands = owned_decoder("failure", hold_stderr_open=True)
    monkeypatch.setattr(preview_cancellation, "DECODE_TIMEOUT_SECONDS", 2)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(instance.preview, 1)
        try:
            with pytest.raises(subprocess.CalledProcessError) as failure:
                future.result(timeout=3)
            assert failure.value.returncode == 7
            assert len(failure.value.stderr) == 64 * 1024
            assert failure.value.stderr.endswith(b"final-error-marker")
            assert children[0].stderr.closed
            assert cache_files(instance) == []
        finally:
            owned_decoder.close_writers()


def test_stderr_flood_retention_is_bounded_before_cancellation(preview_source, owned_decoder, context_api, context):
    import tracemalloc
    instance, source = preview_source
    ready, children, commands = owned_decoder("flood")
    baseline_threads = set(threading.enumerate())

    def running_preview():
        with context_api.request_context(context):
            return instance.preview(1)

    tracemalloc.start()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(running_preview)
            try:
                deadline = time.monotonic() + 10
                flooded = Path(str(ready) + ".flooded")
                while not flooded.is_file() and time.monotonic() < deadline:
                    time.sleep(.01)
                assert flooded.is_file(), "Decoder blocked instead of draining stderr"
                retained, peak = tracemalloc.get_traced_memory()
                context.cancel()
                with pytest.raises(context_api.RequestCancelled):
                    future.result(timeout=3)
                assert peak < 2 * 1024 * 1024, (retained, peak)
                assert children[0].poll() is not None
                assert children[0].stderr.closed
                assert cache_files(instance) == []
            finally:
                context.cancel()
                for child in children:
                    if child.poll() is None:
                        child.kill()
                    child.wait(timeout=3)
        assert not (set(threading.enumerate()) - baseline_threads)
    finally:
        tracemalloc.stop()


def test_active_stderr_flood_checks_cancellation_between_reads(preview_source, owned_decoder, monkeypatch, context_api, context):
    from sfx_model_kit import preview_cancellation
    instance, source = preview_source
    ready, children, commands = owned_decoder("flood")
    original_read = preview_cancellation._read_available
    received = 0

    def cancelling_read(pipe):
        nonlocal received
        block = original_read(pipe)
        received += len(block)
        if received >= 128 * 1024:
            context.cancel()
        return block

    monkeypatch.setattr(preview_cancellation, "_read_available", cancelling_read)
    with context_api.request_context(context), pytest.raises(context_api.RequestCancelled):
        instance.preview(1)
    assert 128 * 1024 <= received <= 128 * 1024 + 8192
    assert not Path(str(ready) + ".flooded").is_file()
    assert children[0].poll() is not None
    assert children[0].stderr.closed
    assert cache_files(instance) == []


def test_stderr_read_error_reaps_decoder_and_cleans_owned_output(preview_source, owned_decoder, monkeypatch):
    from sfx_model_kit import preview_cancellation
    instance, source = preview_source
    ready, children, commands = owned_decoder("flood")
    original_read = preview_cancellation._read_available

    def broken_read(pipe):
        block = original_read(pipe)
        if block:
            raise OSError("stderr pipe failed")
        return block

    monkeypatch.setattr(preview_cancellation, "_read_available", broken_read)
    with pytest.raises(OSError, match="stderr pipe failed"):
        instance.preview(1)
    assert children[0].poll() is not None
    assert children[0].stderr.closed
    assert cache_files(instance) == []
    assert not instance.preview_lock.locked()

import io
import os
import threading

import pytest


def test_raw_pipe_reader_stops_without_parent_closing_input():
    from sfx_model_kit.worker_input import FrameReader

    read_descriptor, write_descriptor = os.pipe()
    stream = os.fdopen(read_descriptor, "rb")
    stopped = threading.Event()
    result = []
    reader = FrameReader(stream, 1025)
    thread = threading.Thread(target=lambda: result.append(reader.readline(stopped)), daemon=True)
    try:
        assert reader.interruptible
        thread.start()
        stopped.set()
        thread.join(timeout=1)
        assert not thread.is_alive()
        assert result == [b""]
    finally:
        stopped.set()
        os.close(write_descriptor)
        thread.join(timeout=2)
        stream.close()


def test_pipe_frames_keep_unicode_boundaries_and_partial_eof():
    from sfx_model_kit.worker_input import FrameReader

    read_descriptor, write_descriptor = os.pipe()
    stream = os.fdopen(read_descriptor, "rb")
    stopped = threading.Event()
    reader = FrameReader(stream, 1025)
    payload = "风声\nsecond\npartial".encode()
    try:
        os.write(write_descriptor, payload)
        os.close(write_descriptor)
        write_descriptor = None
        assert reader.readline(stopped) == "风声\n".encode()
        assert reader.readline(stopped) == b"second\n"
        assert reader.readline(stopped) == b"partial"
        assert reader.readline(stopped) == b""
    finally:
        if write_descriptor is not None:
            os.close(write_descriptor)
        stream.close()


@pytest.mark.parametrize("pipe", [True, False])
def test_partial_request_is_read_with_a_hard_byte_budget(pipe):
    from sfx_model_kit.worker_input import FrameReader

    write_descriptor = None
    if pipe:
        read_descriptor, write_descriptor = os.pipe()
        stream = os.fdopen(read_descriptor, "rb")
        os.write(write_descriptor, b"x" * 2048)
    else:
        stream = io.BytesIO(b"x" * 2048)
    try:
        reader = FrameReader(stream, 1025)
        assert reader.readline(threading.Event()) == b"x" * 1025
    finally:
        if write_descriptor is not None:
            os.close(write_descriptor)
        stream.close()

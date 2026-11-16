import json
import os
import queue
import subprocess
import sys
import threading

import pytest

from sfx_model_kit import desktop_worker
from sfx_model_kit.request_scheduler import DuplicateRequestId, RequestScheduler, WorkerBusy


class ReviewInput:
    def __init__(self):
        self.frames = queue.Queue()
        self.reads = queue.Queue()

    def readline(self, size):
        self.reads.put(size)
        return self.frames.get(timeout=10)

    def send(self, request_id, operation="health", **overrides):
        request = {"version": 1, "id": request_id, "method": operation, "params": {}}
        request.update(overrides)
        self.frames.put((json.dumps(request) + "\n").encode())


class ReviewOutput:
    def __init__(self):
        self.frames = queue.Queue()
        self.owners = set()

    def write(self, frame):
        self.owners.add(threading.get_ident())
        self.frames.put(json.loads(frame))

    def flush(self):
        pass


class ReviewServer:
    def __init__(self, monkeypatch, dispatch, output=None):
        self.input = ReviewInput()
        self.output = output or ReviewOutput()
        self.errors = []
        self.scheduler = None
        ready = threading.Event()
        service = type("ReviewService", (), {"dispatch": staticmethod(dispatch)})()

        def capture_scheduler(*args, **kwargs):
            self.scheduler = RequestScheduler(*args, **kwargs)
            ready.set()
            return self.scheduler

        monkeypatch.setattr(desktop_worker, "RequestScheduler", capture_scheduler)

        def run():
            try:
                desktop_worker.serve(self.input, self.output, service)
            except BaseException as error:
                self.errors.append(error)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        assert ready.wait(2)

    def cleanup(self):
        self.input.frames.put(b"")
        self.thread.join(timeout=0.5)
        if self.thread.is_alive() and self.scheduler.failed.is_set():
            self.scheduler.responses.put(None, timeout=1)
            self.thread.join(timeout=2)
        assert not self.thread.is_alive(), "review cleanup could not stop server"


def test_executor_system_exit_wakes_idle_writer_and_finishes(monkeypatch):
    def dispatch(method, params):
        raise SystemExit("deterministic executor failure")

    server = ReviewServer(monkeypatch, dispatch)
    try:
        server.input.send("executor-exit")
        assert server.scheduler.failed.wait(2)
        server.thread.join(timeout=0.75)
        assert not server.thread.is_alive(), "finish() deadlocks joining an idle writer after executor failure"
        assert len(server.errors) == 1 and isinstance(server.errors[0], SystemExit)
    finally:
        server.cleanup()


@pytest.mark.parametrize("invalid", [{"version": 0}, {"params": []}, {"method": []}])
def test_invalid_duplicate_envelope_cannot_reply_with_active_write_id(monkeypatch, invalid):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def dispatch(method, params):
        calls.append(method)
        entered.set()
        assert release.wait(5)
        return {"committed": True}

    server = ReviewServer(monkeypatch, dispatch)
    try:
        server.input.send("write-id", "annotate")
        assert entered.wait(2)
        server.input.send("write-id", "annotate", **invalid)
        response = server.output.frames.get(timeout=2)
        assert response["id"] is None, "malformed duplicate falsely acknowledges the still-running write"
        assert response["error"]["code"] == "DuplicateRequestId"
        assert calls == ["annotate"]
    finally:
        release.set()
        server.cleanup()


def test_surrogate_request_id_is_rejected_before_dispatch_without_deadlock(monkeypatch):
    calls = []

    def dispatch(method, params):
        calls.append(method)
        return {"committed": True}

    server = ReviewServer(monkeypatch, dispatch)
    try:
        server.input.send("\ud800", "annotate")
        server.input.frames.put(b"")
        server.thread.join(timeout=0.75)
        assert not server.thread.is_alive(), "escaped surrogate ID wedges response encoding and finish()"
        assert not calls, "unencodable response ID must be rejected before executing a write"
        response = server.output.frames.get(timeout=1)
        assert response["id"] is None and "error" in response
    finally:
        server.cleanup()


def test_admission_slot_and_bytes_stay_reserved_until_flush_returns():
    flushing = threading.Event()
    release = threading.Event()

    class SlowFlush(ReviewOutput):
        def flush(self):
            flushing.set()
            assert release.wait(5)

    scheduler = RequestScheduler(lambda method, params: {}, SlowFlush(), desktop_worker.encode_response,
                                 max_in_flight=1, max_request_bytes=10)
    try:
        scheduler.submit("held", "health", {}, 10)
        assert flushing.wait(2)
        with scheduler.condition:
            assert scheduler.pending == {"held": 10}
            assert scheduler.pending_bytes == 10
        with pytest.raises(WorkerBusy):
            scheduler.submit("new", "search", {}, 1)
        with pytest.raises(DuplicateRequestId):
            scheduler.submit("held", "search", {}, 1)
    finally:
        release.set()
        scheduler.finish()
    assert scheduler.pending == {} and scheduler.pending_bytes == 0


@pytest.mark.parametrize("budget", ["slots", "bytes", "lane"])
def test_default_admission_budgets_hold_at_exact_boundaries(budget):
    release = threading.Event()
    entered = queue.Queue()

    def dispatch(method, params):
        entered.put(method)
        assert release.wait(5)
        return {}

    output = ReviewOutput()
    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    methods = ["search", "preview", "annotate", "health", "jobs"]
    accepted = 64 if budget == "slots" else 16 if budget == "bytes" else 33
    request_bytes = 1_048_576 if budget == "bytes" else 1
    try:
        for index in range(accepted):
            method = methods[index % len(methods)] if budget == "slots" else "search"
            scheduler.submit(str(index), method, {}, request_bytes)
            if index == 0:
                assert entered.get(timeout=2) == method
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "search", {}, request_bytes)
        with scheduler.condition:
            assert len(scheduler.pending) == accepted
            assert scheduler.pending_bytes == accepted * request_bytes
            assert all(len(pending) <= 32 for pending in scheduler.queues.values())
    finally:
        release.set()
        scheduler.finish()
    assert output.frames.qsize() == accepted
    assert len(output.owners) == 1
    assert scheduler.pending_bytes == 0


@pytest.mark.parametrize("bad_result", [float("nan"), float("inf"), object(), "\ud800"])
def test_response_encoding_fallback_preserves_id_and_other_lane(bad_result):
    output = ReviewOutput()
    scheduler = RequestScheduler(lambda method, params: bad_result if method == "health" else {"ok": True},
                                 output, desktop_worker.encode_response)
    scheduler.submit("bad-result", "health", {}, 10)
    scheduler.submit("good-result", "jobs", {}, 10)
    scheduler.finish()
    responses = {frame["id"]: frame for frame in list(output.frames.queue)}
    assert "error" in responses["bad-result"]
    assert responses["good-result"]["result"] == {"ok": True}
    assert not scheduler.failed.is_set()


def test_input_error_drains_work_before_raising():
    entered = threading.Event()
    release = threading.Event()
    errors = []
    output = ReviewOutput()

    class FailingInput:
        def __init__(self):
            self.count = 0

        def readline(self, size):
            self.count += 1
            if self.count == 1:
                return b'{"version":1,"id":"accepted","method":"search"}\n'
            assert entered.wait(2)
            raise OSError("deterministic input failure")

    class Service:
        def dispatch(self, method, params):
            entered.set()
            assert release.wait(5)
            return {"drained": True}

    def run():
        try:
            desktop_worker.serve(FailingInput(), output, Service())
        except BaseException as error:
            errors.append(error)

    server = threading.Thread(target=run, daemon=True)
    server.start()
    try:
        assert entered.wait(2)
        assert server.is_alive()
    finally:
        release.set()
        server.join(timeout=3)
    assert not server.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], OSError)
    assert output.frames.get(timeout=1)["result"] == {"drained": True}


def test_output_failure_releases_buffered_input_reader_before_return():
    read_descriptor, write_descriptor = os.pipe()
    stream = os.fdopen(read_descriptor, "rb")
    writing = threading.Event()
    fail_output = threading.Event()
    closed = threading.Event()
    errors = []
    readers = []
    existing_threads = set(threading.enumerate())

    class BrokenOutput:
        def write(self, frame):
            writing.set()
            assert fail_output.wait(5)
            raise BrokenPipeError("deterministic output failure")

        def flush(self):
            pass

    class Service:
        def dispatch(self, method, params):
            return {}

    def run():
        try:
            desktop_worker.serve(stream, BrokenOutput(), Service())
        except BaseException as error:
            errors.append(error)

    def close_input():
        stream.close()
        closed.set()

    server = threading.Thread(target=run, daemon=True)
    closer = threading.Thread(target=close_input, daemon=True)
    server.start()
    try:
        os.write(write_descriptor, b'{"version":1,"id":"accepted","method":"health"}\n')
        assert writing.wait(2)
        readers.extend(thread for thread in threading.enumerate()
                       if thread.name == "sfx-rpc-reader" and thread not in existing_threads)
        assert len(readers) == 1
        fail_output.set()
        server.join(timeout=2)
        assert not server.is_alive()
        assert len(errors) == 1 and isinstance(errors[0], BrokenPipeError)
        closer.start()
        safely_closed = closed.wait(0.5)
        assert safely_closed and not readers[0].is_alive(), (
            f"serve returned with reader_alive={readers[0].is_alive()}, input_closed={safely_closed}; "
            "the pipe write end is still open"
        )
    finally:
        fail_output.set()
        os.close(write_descriptor)
        server.join(timeout=2)
        if closer.ident is not None:
            closer.join(timeout=2)
        for reader in set(readers):
            reader.join(timeout=2)
        if not stream.closed:
            stream.close()


@pytest.mark.parametrize("shutdown", ["broken_output", "eof"])
def test_real_interpreter_pipe_shutdown_exits_cleanly(tmp_path, shutdown):
    program = r'''
import json
import os
import sys
import threading
from sfx_model_kit.desktop_worker import serve

if os.name == "nt":
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)

class Service:
    def dispatch(self, method, params):
        return {"ok": True}

class BrokenOutput:
    def write(self, frame):
        raise BrokenPipeError("child output failure")
    def flush(self):
        pass

mode = sys.argv[1]
try:
    serve(sys.stdin.buffer, BrokenOutput() if mode == "broken_output" else sys.stdout, Service())
except BrokenPipeError:
    if mode != "broken_output":
        raise
readers = [thread.name for thread in threading.enumerate() if thread.name == "sfx-rpc-reader"]
print(json.dumps({"shutdown": mode, "readers": readers}), flush=True)
if readers:
    os._exit(71)
sys.stdin.close()
'''
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", program, shutdown],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=tmp_path, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        process.stdin.write(b'{"version":1,"id":"child","method":"health"}\n')
        process.stdin.flush()
        if shutdown == "eof":
            process.stdin.close()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pytest.fail(f"child interpreter did not finish {shutdown} with bounded shutdown")
        output = process.stdout.read().decode("utf-8")
        errors = process.stderr.read().decode("utf-8", errors="replace")
        responses = [json.loads(line) for line in output.splitlines()]
        assert process.returncode == 0, f"child exit={process.returncode}; stdout={output!r}; stderr={errors!r}"
        assert responses[-1] == {"shutdown": shutdown, "readers": []}
        if shutdown == "eof":
            assert responses[0] == {"version": 1, "id": "child", "result": {"ok": True}}
        assert "Fatal Python error" not in errors
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)
        for pipe in (process.stdin, process.stdout, process.stderr):
            if not pipe.closed:
                pipe.close()


def test_output_failure_wakes_all_lanes_blocked_on_bounded_response_queue():
    writing = threading.Event()
    release_output = threading.Event()
    produced = queue.Queue()
    errors = []

    class FailingOutput:
        def write(self, frame):
            writing.set()
            assert release_output.wait(5)
            raise BrokenPipeError("bounded queue output failure")

        def flush(self):
            pass

    def dispatch(method, params):
        produced.put(method)
        return {"payload": "x" * 1024}

    scheduler = RequestScheduler(dispatch, FailingOutput(), desktop_worker.encode_response)
    methods = ["search", "preview", "annotate", "health", "jobs"]

    def finish():
        try:
            scheduler.finish()
        except BaseException as error:
            errors.append(error)

    finisher = threading.Thread(target=finish, daemon=True)
    try:
        for index in range(64):
            scheduler.submit(str(index), methods[index % len(methods)], {}, 10)
        assert writing.wait(2)
        for _ in range(14):
            produced.get(timeout=2)
        assert scheduler.responses.maxsize == 8
        assert scheduler.responses.qsize() <= 8
        assert len(scheduler.pending) == 64
        release_output.set()
        assert scheduler.failed.wait(2)
        finisher.start()
        finisher.join(timeout=2)
        assert not finisher.is_alive()
        assert not scheduler.writer.is_alive()
        assert not any(executor.is_alive() for executor in scheduler.executors)
        assert len(errors) == 1 and isinstance(errors[0], BrokenPipeError)
    finally:
        release_output.set()
        if finisher.ident is None:
            finisher.start()
        finisher.join(timeout=2)

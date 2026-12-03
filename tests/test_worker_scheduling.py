import ast
import inspect
import json
import queue
import threading

import pytest

from sfx_model_kit import desktop_worker


class InputPipe:
    def __init__(self):
        self.frames = queue.Queue()

    def readline(self, size):
        frame = self.frames.get(timeout=10)
        assert len(frame) <= size
        return frame

    def send(self, request_id, method, params=None):
        self.frames.put((json.dumps({"version": 1, "id": request_id, "method": method,
                                     "params": params or {}}, ensure_ascii=False) + "\n").encode())


class OutputPipe:
    def __init__(self):
        self.frames = queue.Queue()

    def write(self, frame):
        assert frame.endswith("\n") and len(frame.splitlines()) == 1
        self.frames.put(json.loads(frame))

    def flush(self):
        pass

    def receive(self, timeout=2):
        return self.frames.get(timeout=timeout)


class BlockingService:
    def __init__(self, blocked):
        self.blocked = blocked
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = []

    def dispatch(self, method, params):
        self.calls.append((method, threading.get_ident()))
        if method == self.blocked:
            self.entered.set()
            assert self.release.wait(10), "test barrier was not released"
        return {"method": method, "query": params.get("query")}


class RunningServer:
    def __init__(self, service, output=None):
        self.input = InputPipe()
        self.output = output or OutputPipe()
        self.errors = []

        def run():
            try:
                desktop_worker.serve(self.input, self.output, service)
            except BaseException as error:
                self.errors.append(error)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def close(self):
        self.input.frames.put(b"")
        self.thread.join(timeout=5)
        assert not self.thread.is_alive(), "server failed to drain after EOF"
        assert not self.errors


@pytest.mark.parametrize("blocked", ["preview", "prepare_clip", "export", "health", "export_personal_backup"])
def test_query_completes_before_unrelated_blocking_operation_is_released(blocked):
    service = BlockingService(blocked)
    server = RunningServer(service)
    try:
        server.input.send("slow", blocked)
        assert service.entered.wait(2)
        server.input.send("query", "search", {"query": "风声"})
        response = server.output.receive(timeout=0.75)
        assert response == {"version": 1, "id": "query", "result": {"method": "search", "query": "风声"}}
        assert not service.release.is_set()
        service.release.set()
        assert server.output.receive()["id"] == "slow"
    finally:
        service.release.set()
        server.close()


@pytest.mark.parametrize("first,second", [("search", "translate_zh_en"), ("preview", "prepare_clip"),
                                           ("preview_personal_restore", "restore_personal_backup")])
def test_mutable_service_owners_remain_serial_within_each_lane(first, second):
    service = BlockingService(first)
    server = RunningServer(service)
    try:
        server.input.send("first", first)
        assert service.entered.wait(2)
        server.input.send("second", second)
        server.input.send("probe", "jobs")
        assert server.output.receive(timeout=0.75)["id"] == "probe"
        assert second not in [method for method, _ in service.calls]
        service.release.set()
        assert {server.output.receive()["id"], server.output.receive()["id"]} == {"first", "second"}
        owners = {owner for method, owner in service.calls if method in (first, second)}
        assert len(owners) == 1
    finally:
        service.release.set()
        server.close()


def test_capabilities_are_protocol_owned_and_do_not_dispatch_to_service():
    service = BlockingService("unused")
    server = RunningServer(service)
    try:
        server.input.send("handshake", "worker_capabilities")
        assert server.output.receive() == {"version": 1, "id": "handshake", "result": {
            "multiplexVersion": 2, "schedulingVersion": 1, "schedulingOwnerVersion": 1,
            "maxInFlight": 64, "maxControlInFlight": 8,
            "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail", "audition"]}}
        assert not service.calls
    finally:
        server.close()


def test_eof_drains_already_accepted_work_without_early_service_teardown():
    service = BlockingService("preview")
    server = RunningServer(service)
    try:
        server.input.send("accepted", "preview")
        assert service.entered.wait(2)
        server.input.frames.put(b"")
        assert server.thread.is_alive()
        service.release.set()
        assert server.output.receive()["id"] == "accepted"
        server.thread.join(timeout=3)
        assert not server.thread.is_alive()
        assert not server.errors
    finally:
        service.release.set()
        server.close()


def test_duplicate_inflight_id_is_fatal_without_dispatching_twice():
    service = BlockingService("preview")
    server = RunningServer(service)
    try:
        server.input.send("duplicate", "preview")
        assert service.entered.wait(2)
        server.input.send("duplicate", "search")
        response = server.output.receive(timeout=0.75)
        assert response["id"] is None
        assert response["error"]["code"] == "DuplicateRequestId"
        assert [method for method, _ in service.calls] == ["preview"]
    finally:
        service.release.set()
        server.close()


def test_lane_registry_covers_every_actual_service_dispatch_method():
    from sfx_model_kit.desktop_service import DesktopService
    from sfx_model_kit.request_scheduler import METHOD_LANES

    source = ast.parse(inspect.getsource(inspect.getmodule(DesktopService)))
    dispatch = next(node for node in ast.walk(source) if isinstance(node, ast.FunctionDef) and node.name == "dispatch")
    methods = next(node.value for node in dispatch.body if isinstance(node, ast.Assign))
    names = {node.value for node in methods.keys}
    # Include literal routes dispatched before the bound-method table.
    for branch in dispatch.body:
        if not isinstance(branch, ast.If) or not isinstance(branch.test, ast.Compare):
            continue
        condition = branch.test
        if (
            isinstance(condition.left, ast.Name) and condition.left.id == "method"
            and len(condition.ops) == 1 and isinstance(condition.ops[0], ast.In)
            and isinstance(condition.comparators[0], ast.Tuple)
        ):
            names.update(item.value for item in condition.comparators[0].elts)
    assert set(METHOD_LANES) == names | {"worker_capabilities", "cancel_request"}
    assert {METHOD_LANES[method] for method in ("search", "translate_zh_en", "classify", "import_index")} == {"query"}
    assert {METHOD_LANES[method] for method in ("preview", "prepare_clip", "export")} == {"media"}
    assert {METHOD_LANES[method] for method in ("library_health", "preview_library_mapping")} == {"maintenance"}


@pytest.mark.parametrize("limits,first_bytes,second_bytes", [
    ({"max_in_flight": 1}, 10, 10),
    ({"max_request_bytes": 15}, 10, 6),
])
def test_admission_limits_fail_explicitly_without_dispatching_extra_work(limits, first_bytes, second_bytes):
    from sfx_model_kit.request_scheduler import RequestScheduler, WorkerBusy

    service = BlockingService("preview")
    output = OutputPipe()
    scheduler = RequestScheduler(service.dispatch, output, desktop_worker.encode_response, **limits)
    try:
        scheduler.submit("first", "preview", {}, first_bytes)
        assert service.entered.wait(2)
        with pytest.raises(WorkerBusy):
            scheduler.submit("second", "search", {}, second_bytes)
        assert [method for method, _ in service.calls] == ["preview"]
    finally:
        service.release.set()
        scheduler.finish()


def test_full_media_queue_does_not_consume_query_lane_capacity():
    from sfx_model_kit.request_scheduler import RequestScheduler, WorkerBusy

    service = BlockingService("preview")
    output = OutputPipe()
    scheduler = RequestScheduler(service.dispatch, output, desktop_worker.encode_response, max_lane_pending=1)
    try:
        scheduler.submit("running", "preview", {}, 10)
        assert service.entered.wait(2)
        scheduler.submit("queued", "prepare_clip", {}, 10)
        with pytest.raises(WorkerBusy):
            scheduler.submit("rejected", "export", {}, 10)
        scheduler.submit("query", "search", {}, 10)
        assert output.receive()["id"] == "query"
    finally:
        service.release.set()
        scheduler.finish()
    assert "export" not in [method for method, _ in service.calls]


def test_output_failure_exits_server_without_waiting_for_more_stdin():
    class BrokenOutput(OutputPipe):
        def write(self, frame):
            raise BrokenPipeError("reader is gone")

    service = BlockingService("unused")
    server = RunningServer(service, BrokenOutput())
    try:
        server.input.send("first", "search")
        server.thread.join(timeout=3)
        assert not server.thread.is_alive()
        assert len(server.errors) == 1 and isinstance(server.errors[0], BrokenPipeError)
    finally:
        server.input.frames.put(b"")


def test_scheduler_refuses_new_work_after_drain():
    from sfx_model_kit.request_scheduler import RequestScheduler

    scheduler = RequestScheduler(BlockingService("unused").dispatch, OutputPipe(), desktop_worker.encode_response)
    scheduler.finish()
    with pytest.raises(RuntimeError, match="closed"):
        scheduler.submit("late", "search", {}, 10)

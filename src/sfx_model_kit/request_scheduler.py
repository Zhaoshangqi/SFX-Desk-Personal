from __future__ import annotations

from collections import deque
import queue
import re
import threading
import traceback

from .request_context import RequestCancelled, RequestContext, request_context


LANES = ("query", "media", "maintenance", "status", "control", "thumbnail", "audition")
MAX_IN_FLIGHT = 64
MAX_CONTROL_IN_FLIGHT = 8
MAX_CONTROL_BYTES = 4096
MAX_REJECTED_IN_FLIGHT = 8
MAX_OWNER_DOMAINS = 1024
SCOPES = {"search": "search", "batch": "search", "preview": "preview",
          "reference_preview": "preview_external_reference", "thumbnail": "waveform_thumbnail"}
PROTOCOL_METHODS = {"worker_capabilities", "cancel_request"}
METHOD_LANES = {
    "waveform_thumbnail": "thumbnail",
    "package_cover": "thumbnail",
    "package_covers": "thumbnail",
    "search_progress": "control",
    **dict.fromkeys(("search", "search_result_facets", "similarity_variants", "translate_zh_en", "classify", "import_index", "remove_library"), "query"),
    **dict.fromkeys(("save_workspace", "delete_workspace", "select_workspace"), "maintenance"),
    **dict.fromkeys(("library_health", "preview_library_mapping"), "maintenance"),
    **dict.fromkeys(("list_search_nodes", "save_search_node", "update_search_node", "delete_search_node"), "maintenance"),
    **dict.fromkeys(("preview", "preview_external_reference", "prepare_clip", "export"), "media"),
    **dict.fromkeys(("annotate", "list_projects", "load_project", "save_project", "effect_presets", "delete_project", "delete_effect_preset",
                     "organization", "batch_annotate", "save_collection", "delete_collection",
                     "reorder_collections", "edit_playlist", "save_search", "delete_search",
                     "favorite_library", "record_interaction", "export_personal_backup",
                     "preview_personal_restore", "restore_personal_backup", "retry_search_history",
                     "begin_reference_upload", "append_reference_upload", "seal_reference_upload",
                     "start_reference_upload", "release_reference_upload"), "maintenance"),
    **dict.fromkeys(("health", "facets", "list_workspaces", "browse_paths", "detail", "playlist_items", "render_history", "search_history_status"), "status"),
    **dict.fromkeys(("worker_capabilities", "cancel_request", "start_external_reference", "external_reference_status",
                     "cancel_external_reference", "start_scan", "jobs", "control_job",
                     "render_project", "cancel_render"), "control"),
}


class WorkerBusy(RuntimeError):
    pass


class DuplicateRequestId(ValueError):
    pass


def validate_scheduling(value, method=None):
    if (not isinstance(value, dict) or set(value) not in ({"scope", "generation"}, {"scope", "generation", "owner"})
            or not isinstance(value["scope"], str) or value["scope"] not in SCOPES
            or type(value["generation"]) is not int or not 1 <= value["generation"] <= 9_007_199_254_740_991):
        raise ValueError("Invalid request scheduling token")
    if "owner" in value and (not isinstance(value["owner"], str)
                             or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value["owner"]) is None):
        raise ValueError("Invalid request scheduling owner")
    scope = value["scope"]
    if method is not None and SCOPES[scope] != method and (scope, method) != ("thumbnail", "package_covers"):
        raise ValueError("Scheduling scope does not support this method")
    return dict(value)


def error_response(request_id, error):
    return {"version": 1, "id": request_id,
            "error": {"code": type(error).__name__,
                      "message": str(error)[:4096].encode("utf-8", errors="replace").decode("utf-8")}}


class RequestScheduler:
    def __init__(self, dispatch, output_stream, encode_response, *, max_in_flight=MAX_IN_FLIGHT,
                 max_request_bytes=16_777_216, max_lane_pending=32, response_slots=8):
        for limit in (max_in_flight, max_request_bytes, max_lane_pending, response_slots):
            if type(limit) is not int or limit <= 0:
                raise ValueError("Scheduler limits must be positive integers")
        self.dispatch = dispatch
        self.output_stream = output_stream
        self.encode_response = encode_response
        self.max_in_flight = max_in_flight
        self.max_request_bytes = max_request_bytes
        self.max_lane_pending = max_lane_pending
        self.condition = threading.Condition()
        self.pending = {}
        self.pending_bytes = 0
        self.control_pending = set()
        self.rejected_pending = set()
        self.contexts = {}
        self.scopes = {(scope, None): {"latest": 0, "cancelled": 0, "context": None} for scope in SCOPES}
        self.foreground_streak = 0
        self.queues = {lane: deque() for lane in LANES}
        self.closed = False
        self.failed = threading.Event()
        self.failure = None
        self.responses = queue.Queue(maxsize=response_slots)
        self.urgent_responses = queue.Queue(maxsize=max_in_flight + MAX_CONTROL_IN_FLIGHT + MAX_REJECTED_IN_FLIGHT + 1)
        self.writer_closing = threading.Event()
        self.writer = threading.Thread(target=self._write_responses, name="sfx-rpc-writer", daemon=True)
        self.executors = [threading.Thread(target=self._execute, args=(lane,),
                                          name="sfx-rpc-" + lane, daemon=True) for lane in LANES]
        self.writer.start()
        for executor in self.executors:
            executor.start()

    def submit(self, request_id, method, params, request_bytes, scheduling=None):
        scheduling = validate_scheduling(scheduling, method) if scheduling is not None else None
        cancellation = validate_scheduling(params) if method == "cancel_request" else None
        if method == "worker_capabilities" and params:
            raise ValueError("Capabilities do not accept parameters")
        discarded = []
        result = None
        with self.condition:
            if self.closed or self.failed.is_set():
                raise RuntimeError("Worker scheduler is closed")
            if request_id in self.pending:
                raise DuplicateRequestId("Duplicate in-flight worker request ID")
            if method not in METHOD_LANES:
                raise ValueError("Unknown worker method")
            if type(request_bytes) is not int or request_bytes <= 0:
                raise ValueError("Invalid request byte count")
            lane = METHOD_LANES[method]
            if method == "preview" and params.get("phase") == "region":
                lane = "audition"
            if method in PROTOCOL_METHODS:
                if len(self.control_pending) >= MAX_CONTROL_IN_FLIGHT or request_bytes > MAX_CONTROL_BYTES:
                    raise WorkerBusy("Worker protocol control queue is full")
                if cancellation is not None:
                    domain = (cancellation["scope"], cancellation.get("owner"))
                    scope_state = self._scope_state(domain)
                self.pending[request_id] = request_bytes
                self.control_pending.add(request_id)
                if cancellation is not None:
                    generation = cancellation["generation"]
                    scope_state["cancelled"] = max(scope_state["cancelled"], generation)
                    status, discarded = self._cancel_through(domain, generation)
                    result = {**cancellation, "status": status}
                else:
                    result = {"multiplexVersion": 2, "schedulingVersion": 1, "schedulingOwnerVersion": 1,
                              "maxInFlight": MAX_IN_FLIGHT, "maxControlInFlight": MAX_CONTROL_IN_FLIGHT,
                              "lanes": list(LANES)}
            else:
                if scheduling is not None:
                    domain = (scheduling["scope"], scheduling.get("owner"))
                    scope_state = self.scopes.get(domain)
                    if scope_state is not None and scheduling["generation"] <= max(scope_state["latest"], scope_state["cancelled"]):
                        raise RequestCancelled()
                if (len(self.pending) - len(self.control_pending) - len(self.rejected_pending) >= self.max_in_flight
                        or self.pending_bytes + request_bytes > self.max_request_bytes
                        or len(self.queues[lane]) >= self.max_lane_pending):
                    raise WorkerBusy("AI后台请求队列已满，请等待当前操作后重试")
                if scheduling is not None:
                    scope_state = self._scope_state(domain)
                context = RequestContext() if scheduling is not None else None
                self.pending[request_id] = request_bytes
                self.pending_bytes += request_bytes
                if scheduling is not None:
                    _, discarded = self._cancel_through(domain, scheduling["generation"] - 1)
                    scope_state["latest"] = scheduling["generation"]
                    scope_state["context"] = context
                    self.contexts[request_id] = (scheduling, context)
                self.queues[lane].append((request_id, method, params, context))
            self.condition.notify_all()
        for discarded_id in discarded:
            self._emit(error_response(discarded_id, RequestCancelled()), discarded_id)
        if result is not None:
            self._emit({"version": 1, "id": request_id, "result": result}, request_id)

    def _scope_state(self, domain):
        if domain not in self.scopes:
            if len(self.scopes) >= len(SCOPES) + MAX_OWNER_DOMAINS:
                raise WorkerBusy("Worker scheduling owner capacity is full")
            self.scopes[domain] = {"latest": 0, "cancelled": 0, "context": None}
        return self.scopes[domain]

    def _cancel_through(self, domain, generation):
        status = "not_found"
        for scheduling, context in self.contexts.values():
            if (scheduling["scope"], scheduling.get("owner")) == domain and scheduling["generation"] <= generation:
                outcome = context.cancel()
                if scheduling["generation"] == generation:
                    status = outcome
        scope_state = self.scopes[domain]
        if scope_state["latest"] == generation and scope_state["context"] is not None:
            status = scope_state["context"].cancel()
        discarded = []
        for lane, pending in self.queues.items():
            retained = deque()
            for item in pending:
                context = item[3]
                if context is not None and context.cancelled.is_set():
                    context.finish()
                    discarded.append(item[0])
                else:
                    retained.append(item)
            self.queues[lane] = retained
        return status, discarded

    def _next(self, lane):
        pending = self.queues[lane]
        if lane != "query":
            return pending.popleft()
        foreground = next((item for item in pending if item[0] not in self.contexts
                           or self.contexts[item[0]][0]["scope"] != "batch"), None)
        background = next((item for item in pending if item[0] in self.contexts
                           and self.contexts[item[0]][0]["scope"] == "batch"), None)
        if background is not None and (foreground is None or self.foreground_streak >= 8):
            selected = background
            self.foreground_streak = 0
        else:
            selected = foreground
            self.foreground_streak = min(8, self.foreground_streak + 1) if background is not None else 0
        pending.remove(selected)
        return selected

    def check_request_id(self, request_id):
        with self.condition:
            if request_id in self.pending:
                raise DuplicateRequestId("Duplicate in-flight worker request ID")

    def reject(self, request_id, error):
        with self.condition:
            if request_id is not None:
                if request_id in self.pending:
                    raise DuplicateRequestId("Duplicate in-flight worker request ID")
                if len(self.rejected_pending) >= MAX_REJECTED_IN_FLIGHT:
                    raise RuntimeError("Too many unacknowledged rejected worker requests")
                self.pending[request_id] = 0
                self.rejected_pending.add(request_id)
        self._emit(error_response(request_id, error), request_id)

    def _fail(self, error):
        with self.condition:
            if self.failure is None:
                self.failure = error
            self.failed.set()
            self.condition.notify_all()

    def _emit(self, response, completed_id=None):
        try:
            encoded = self.encode_response(response)
        except Exception as error:
            response = error_response(response.get("id"), error)
            encoded = self.encode_response(response)
        if "error" in response or completed_id is None or completed_id in self.control_pending:
            try:
                self.urgent_responses.put_nowait((completed_id, encoded))
            except queue.Full as error:
                self._fail(RuntimeError("Worker protocol response capacity exceeded"))
                raise RuntimeError("Worker protocol response capacity exceeded") from error
            return
        while not self.failed.is_set():
            try:
                self.responses.put((completed_id, encoded), timeout=0.05)
                return
            except queue.Full:
                continue

    def _execute(self, lane):
        try:
            while True:
                with self.condition:
                    while not self.queues[lane] and not self.closed and not self.failed.is_set():
                        self.condition.wait()
                    if self.failed.is_set() or (self.closed and not self.queues[lane]):
                        return
                    request_id, method, params, context = self._next(lane)
                try:
                    with request_context(context):
                        if context is not None:
                            context.start()
                        result = self.dispatch(method, params)
                        if context is not None:
                            context.commit()
                    response = {"version": 1, "id": request_id, "result": result}
                except Exception as error:
                    if not isinstance(error, RequestCancelled):
                        traceback.print_exc()
                    response = error_response(request_id, error)
                finally:
                    if context is not None:
                        context.finish()
                self._emit(response, request_id)
        except BaseException as error:
            self._fail(error)

    def _write_responses(self):
        try:
            urgent_streak = 0
            while not self.failed.is_set():
                try:
                    if urgent_streak >= 8 and not self.responses.empty():
                        item = self.responses.get_nowait()
                        urgent_streak = 0
                    elif not self.urgent_responses.empty():
                        item = self.urgent_responses.get_nowait()
                        urgent_streak += 1
                    else:
                        item = self.responses.get(timeout=0.05)
                        urgent_streak = 0
                except queue.Empty:
                    if self.writer_closing.is_set() and self.responses.empty() and self.urgent_responses.empty():
                        return
                    continue
                completed_id, encoded = item
                self.output_stream.write(encoded)
                self.output_stream.flush()
                if completed_id is not None:
                    with self.condition:
                        size = self.pending.pop(completed_id)
                        if completed_id in self.control_pending:
                            self.control_pending.remove(completed_id)
                        elif completed_id in self.rejected_pending:
                            self.rejected_pending.remove(completed_id)
                        else:
                            self.pending_bytes -= size
                        self.contexts.pop(completed_id, None)
        except BaseException as error:
            self._fail(error)

    def finish(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        for executor in self.executors:
            executor.join()
        self.writer_closing.set()
        self.writer.join()
        if self.failure is not None:
            raise self.failure

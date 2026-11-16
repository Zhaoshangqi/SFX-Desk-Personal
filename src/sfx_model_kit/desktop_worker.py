import argparse
import faulthandler
import json
import math
import os
import queue
import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

from .desktop_service import DesktopService
from .data_ownership import WorkerOwnership
from .request_scheduler import DuplicateRequestId, RequestScheduler
from .worker_input import FrameReader
from .gpu_components import configure_gpu_cache

MAX_REQUEST_BYTES = 1_048_576
MAX_RESPONSE_BYTES = 8_388_608
_process_ownership = None


def encode_response(response):
    fragments = []
    length = 1
    for fragment in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(response):
        length += len(fragment.encode("utf-8"))
        if length > MAX_RESPONSE_BYTES:
            raise ValueError("Worker response exceeds 8 MiB limit")
        fragments.append(fragment)
    return "".join(fragments) + "\n"


def reject_constant(value):
    raise ValueError("Non-finite JSON number: " + value)


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number exceeds finite range")
    return number


def receive_frames(frame_reader, frames, stopped):
    while not stopped.is_set():
        try:
            item = frame_reader.readline(stopped)
        except BaseException as error:
            item = error
        while not stopped.is_set():
            try:
                frames.put(item, timeout=0.05)
                break
            except queue.Full:
                continue
        if isinstance(item, BaseException) or not item or len(item) > MAX_REQUEST_BYTES or not item.endswith(b"\n"):
            return


def record_lifecycle(reason, *, error=None, **details):
    entry = {'time': datetime.now(timezone.utc).isoformat(), 'pid': os.getpid(), 'reason': reason, **details}
    if error is not None:
        entry.update(errorType=type(error).__name__, error=str(error)[:512])
    try:
        print('SFX worker lifecycle: ' + json.dumps(entry, ensure_ascii=False), file=sys.stderr, flush=True)
    except Exception:
        pass


def serve(input_stream, output_stream, service):
    frames = queue.Queue(maxsize=1)
    stopped = threading.Event()
    frame_reader = FrameReader(input_stream, MAX_REQUEST_BYTES + 1)
    scheduler = RequestScheduler(service.dispatch, output_stream, encode_response)
    reader = threading.Thread(target=receive_frames, args=(frame_reader, frames, stopped),
                              name="sfx-rpc-reader", daemon=True)
    reader.start()
    exit_reason = 'scheduler_failed'
    exit_error = None
    frame_count = 0
    last_request = {}
    try:
        while not scheduler.failed.is_set():
            try:
                line = frames.get(timeout=0.05)
            except queue.Empty:
                continue
            if isinstance(line, BaseException):
                exit_reason, exit_error = 'input_read_error', line
                raise line
            if not line:
                exit_reason = 'input_eof'
                return
            frame_count += 1
            request_id = None
            oversized = len(line) > MAX_REQUEST_BYTES
            try:
                if oversized or not line.endswith(b"\n"):
                    raise ValueError("Worker request exceeds 1 MiB or is missing its newline")
                request = json.loads(line.decode("utf-8"), parse_constant=reject_constant, parse_float=finite_float)
                if not isinstance(request, dict):
                    raise ValueError("Invalid worker envelope")
                candidate_id = request.get("id")
                if isinstance(candidate_id, str) and 0 < len(candidate_id) <= 128:
                    candidate_id.encode("utf-8")
                    scheduler.check_request_id(candidate_id)
                    request_id = candidate_id
                    last_request = {'id': request_id, 'method': str(request.get('method', ''))[:80]}
                if type(request.get("version")) is not int or request["version"] != 1 or request_id is None:
                    raise ValueError("Invalid worker protocol version or request ID")
                if not isinstance(request.get("method"), str) or not 0 < len(request["method"]) <= 80 or not isinstance(request.get("params", {}), dict):
                    raise ValueError("Invalid worker method or parameters")
                if "scheduling" in request and request["scheduling"] is None:
                    raise ValueError("Scheduling token must be an object")
                scheduler.submit(request_id, request["method"], request.get("params", {}), len(line),
                                 scheduling=request.get("scheduling"))
            except DuplicateRequestId as error:
                exit_reason, exit_error = 'duplicate_request_id', error
                scheduler.reject(None, error)
                return
            except Exception as error:
                traceback.print_exc(file=sys.stderr)
                scheduler.reject(request_id, error)
                if request_id is None:
                    exit_reason = ('oversized_request' if oversized else 'partial_request'
                                   if not line.endswith(b'\n') else 'invalid_envelope')
                    exit_error = error
                    return
            if oversized or not line.endswith(b"\n"):
                exit_reason = 'oversized_request' if oversized else 'partial_request'
                return
    finally:
        record_lifecycle(exit_reason, error=exit_error or scheduler.failure, frames=frame_count,
                         lastRequest=last_request, inputEof=frame_reader.eof,
                         inputEofReason=frame_reader.eof_reason, lastAvailableBytes=frame_reader.last_available)
        stopped.set()
        try:
            scheduler.finish()
        except BaseException as error:
            record_lifecycle('scheduler_finish_error', error=error, frames=frame_count,
                             lastRequest=last_request)
            raise
        finally:
            reader.join(timeout=1 if frame_reader.interruptible else 0.05)
            if reader.is_alive() and frame_reader.interruptible:
                raise RuntimeError("Worker pipe reader failed to stop")


def main():
    global _process_ownership
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--desktop-session")
    args = parser.parse_args()
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.stdout.flush()
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n", buffering=1) as protocol_output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        sys.stdout = sys.stderr
        faulthandler.enable(file=sys.stderr, all_threads=True)
        _process_ownership = WorkerOwnership(args.data, args.desktop_session)
        configure_gpu_cache(args.data)
        service = DesktopService(args.data, args.models)
        try:
            service.start_search_warmup()
            serve(sys.stdin.buffer, protocol_output, service)
        finally:
            record_lifecycle('service_close_started')
            try:
                service.close()
            except BaseException as error:
                record_lifecycle('service_close_error', error=error)
                raise
            else:
                record_lifecycle('service_close_completed')


if __name__ == "__main__":
    main()

import io
import json

from sfx_model_kit import desktop_worker


class Service:
    def __init__(self, result=None):
        self.calls = []
        self.result = {"ok": True} if result is None else result

    def dispatch(self, method, params):
        self.calls.append((method, params))
        return self.result


def exchange(payload, service=None):
    output = io.StringIO()
    service = service or Service()
    desktop_worker.serve(io.BytesIO(payload), output, service)
    return [json.loads(line) for line in output.getvalue().splitlines()], service


def test_invalid_envelopes_and_non_finite_parameters_never_dispatch():
    payloads = [[], {"version": True, "id": "id", "method": "health"},
                {"version": 1, "id": "id", "method": ["health"]},
                {"version": 1, "id": "x" * 129, "method": "health"},
                {"version": 1, "id": "id", "method": "search", "params": {"limit": float("nan")}}]
    for payload in payloads:
        responses, service = exchange((json.dumps(payload) + "\n").encode())
        assert "error" in responses[0]
        assert not service.calls


def test_response_serialization_failure_preserves_id_and_next_request():
    request = b'{"version":1,"id":"test-id","method":"health"}\n'
    responses, service = exchange(request + request.replace(b"test-id", b"next-id"), Service({"number": float("nan")}))
    assert len(responses) == 2 and len(service.calls) == 2
    assert {item["id"] for item in responses} == {"test-id", "next-id"}
    assert all("error" in item for item in responses)


def test_overflowing_json_number_is_not_dispatched_as_infinity():
    responses, service = exchange(b'{"version":1,"id":"overflow","method":"search","params":{"limit":1e999}}\n')
    assert "error" in responses[0]
    assert not service.calls


def test_response_size_cap_and_utf8_payload():
    request = '{"version":1,"id":"中文-id","method":"health"}\n'.encode()
    responses, service = exchange(request, Service({"large": "中" * 3_000_000}))
    assert "error" in responses[0]
    assert responses[0]["id"] == "中文-id"
    assert len(service.calls) == 1


def test_oversized_request_terminates_stream_without_reading_unbounded_line():
    class BoundedInput(io.BytesIO):
        def readline(self, size=-1):
            assert 0 < size <= 1_048_577
            return super().readline(size)

    output = io.StringIO()
    service = Service()
    payload = b" " * 2_000_000 + b'\n{"version":1,"id":"next","method":"health"}\n'
    stream = BoundedInput(payload)
    desktop_worker.serve(stream, output, service)
    assert not service.calls
    assert stream.tell() <= 1_048_577
    assert "error" in json.loads(output.getvalue())


def test_normal_request_preserves_unicode_and_result():
    responses, service = exchange('{"version":1,"id":"正常","method":"search","params":{"query":"风声"}}\n'.encode())
    assert responses == [{"version": 1, "id": "正常", "result": {"ok": True}}]
    assert service.calls == [("search", {"query": "风声"})]

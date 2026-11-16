import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_result_pages import verify_complete_result_pages


class Pages:
    def __init__(self, rows, mutate=None):
        self.rows = rows
        self.mutate = mutate
        self.calls = []

    def request(self, method, parameters, timeout):
        assert method == "search" and timeout == 60
        assert set(parameters) == {"session_id", "offset", "limit"}
        assert parameters["session_id"] == "proof-session"
        self.calls.append(parameters)
        offset = parameters["offset"]
        result = {"sessionId": "proof-session", "total": len(self.rows), "totalIsExact": True,
                  "results": self.rows[offset:offset + parameters["limit"]],
                  "hasMore": offset + parameters["limit"] < len(self.rows)}
        if self.mutate:
            self.mutate(result)
        return result


@pytest.mark.parametrize("count", [0, 1, 200, 201, 1053])
def test_complete_page_proof_includes_off_page_rows_and_empty_end(count):
    rows = [{"id": index + 1, "fileName": f"声音{index}", "score": index / 7} for index in range(count)]
    worker = Pages(rows)
    proof = verify_complete_result_pages(worker, {"sessionId": "proof-session", "total": count})
    encoded = b"".join(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n" for row in rows)
    assert proof["completeRowsSha256"] == hashlib.sha256(encoded).hexdigest()
    assert proof["total"] == count
    assert worker.calls[-1]["offset"] >= count
    assert proof["pagesIncludingEmptyEnd"] == len(worker.calls)


@pytest.mark.parametrize("field,value", [("sessionId", "foreign"), ("total", 99), ("totalIsExact", False), ("hasMore", True), ("results", [])])
def test_complete_page_proof_rejects_inconsistent_response(field, value):
    worker = Pages([{"id": 1}], lambda page: page.update({field: value}))
    with pytest.raises(AssertionError):
        verify_complete_result_pages(worker, {"sessionId": "proof-session", "total": 1})


def test_complete_page_proof_rejects_duplicate_ids_across_pages():
    worker = Pages([{"id": 1}, {"id": 2}, {"id": 1}])
    with pytest.raises(AssertionError, match="repeated"):
        verify_complete_result_pages(worker, {"sessionId": "proof-session", "total": 3}, page_size=2)


def test_complete_page_proof_detects_changed_off_page_score_and_order():
    rows = [{"id": index + 1, "score": index / 7} for index in range(201)]
    first = {"sessionId": "proof-session", "total": len(rows)}
    expected = verify_complete_result_pages(Pages(rows), first)
    rows[-1] = {**rows[-1], "score": -99}
    changed = verify_complete_result_pages(Pages(rows), first)
    assert expected["completeRowsSha256"] != changed["completeRowsSha256"]
    assert expected["orderedIdsSha256"] == changed["orderedIdsSha256"]
    rows[-2:] = reversed(rows[-2:])
    reordered = verify_complete_result_pages(Pages(rows), first)
    assert changed["orderedIdsSha256"] != reordered["orderedIdsSha256"]

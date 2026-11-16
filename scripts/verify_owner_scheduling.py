import json
import uuid


def verify_owner_scheduling(request, process):
    owner_a = f"qa-{uuid.uuid4()}"
    owner_b = f"qa-{uuid.uuid4()}"
    owner_c = f"qa-{uuid.uuid4()}"
    cancelled = {"scope": "search", "generation": 5, "owner": owner_a}
    before = request("cancel_request", cancelled)
    assert before == {**cancelled, "status": "not_found"}, before
    rejected = request("search", {"query": "tone", "mode": "keyword"}, scheduling=cancelled, expected_error="RequestCancelled")
    first_b = request("search", {"query": "tone", "mode": "keyword"}, scheduling={"scope": "search", "generation": 1, "owner": owner_b})
    next_a = request("search", {"query": "tone", "mode": "keyword"}, scheduling={"scope": "search", "generation": 6, "owner": owner_a})
    assert first_b["results"] and next_a["results"], (first_b, next_a)
    committed = request("cancel_request", {"scope": "search", "generation": 6, "owner": owner_a})
    assert committed["owner"] == owner_a and committed["status"] == "committed", committed
    legacy = request("search", {"query": "tone", "mode": "keyword"}, scheduling={"scope": "search", "generation": 3})
    batch = request("search", {"query": "tone", "mode": "keyword"}, scheduling={"scope": "batch", "generation": 1, "owner": owner_a})
    assert legacy["results"] and batch["results"], (legacy, batch)
    requests = [
        {"id": str(uuid.uuid4()), "method": "search", "params": {"query": "a clear sine wave tone", "mode": "semantic"}, "scheduling": {"scope": "search", "generation": 7, "owner": owner_a}},
        {"id": str(uuid.uuid4()), "method": "search", "params": {"query": "tone", "mode": "keyword"}, "scheduling": {"scope": "search", "generation": 2, "owner": owner_b}},
        {"id": str(uuid.uuid4()), "method": "cancel_request", "params": {"scope": "search", "generation": 100, "owner": owner_c}},
    ]
    for envelope in requests:
        process.stdin.write(json.dumps({"version": 1, **envelope}) + "\n")
    process.stdin.flush()
    responses = {}
    for _response_index in requests:
        response = json.loads(process.stdout.readline())
        assert response["id"] not in responses, response
        responses[response["id"]] = response
    assert set(responses) == {envelope["id"] for envelope in requests}, responses
    for envelope in requests[:2]:
        result = responses[envelope["id"]]
        assert "error" not in result and result["result"]["results"], result
    foreign_cancel = responses[requests[2]["id"]]["result"]
    assert foreign_cancel == {**requests[2]["params"], "status": "not_found"}, foreign_cancel
    return {"owners": [owner_a, owner_b, owner_c], "cancelBeforeAdmission": before, "cancelledRequest": rejected,
            "afterCommit": committed, "legacyAndBatchRemainLive": True, "independentBurst": list(responses.values()),
            "bothOwnersReturnedResults": True, "timingBoundary": "Controlled running/queued cancellation is covered by scheduler tests; this packaged burst does not assert dispatch timing."}

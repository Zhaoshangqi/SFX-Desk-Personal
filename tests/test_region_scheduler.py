import threading

import pytest

from sfx_model_kit import desktop_worker
from sfx_model_kit.request_scheduler import LANES, SCOPES, RequestScheduler, WorkerBusy
from test_region_preview import region_case, IDENTITY
from test_request_scheduler_owners import owner_scheduler, owner_token
from test_worker_scheduling import OutputPipe


def test_region_uses_seventh_lane_without_expanding_scheduling_scopes():
    assert LANES == ("query", "media", "maintenance", "status", "control", "thumbnail", "audition")
    assert SCOPES == {"search": "search", "batch": "search", "preview": "preview",
                      "reference_preview": "preview_external_reference", "thumbnail": "waveform_thumbnail"}


def test_region_finishes_with_running_and_pending_prepare_clip_on_media(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("slow-export", method="prepare_clip", block=True)
    assert harness.entered.get(timeout=2) == "slow-export"
    harness.submit("queued-export", method="prepare_clip")
    harness.submit("audition", owner_token("waveform-selection", scope="preview"), "preview", phase="region")
    assert harness.receive()["audition"]["result"] == {"name": "audition"}
    assert not harness.release.is_set()
    assert harness.calls == ["slow-export", "audition"]


@pytest.mark.parametrize("method,phase", [("preview", None), ("preview", "complete"), ("preview", "waveform"),
                                        ("preview", "Region"), ("preview", True), ("prepare_clip", "region"),
                                        ("export", "region"), ("preview_external_reference", "region")])
def test_only_exact_preview_region_escapes_media_queue(owner_scheduler, method, phase):
    harness = owner_scheduler()
    harness.submit("blocker", method="prepare_clip", block=True)
    assert harness.entered.get(timeout=2) == "blocker"
    harness.submit("waiting", method=method, **({} if phase is None else {"phase": phase}))
    with harness.scheduler.condition:
        assert [item[0] for item in harness.scheduler.queues["media"]] == ["waiting"]
        assert not harness.scheduler.queues["audition"]


def test_region_supersession_isolated_from_whole_preview_owner(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("whole", owner_token("list-preview", scope="preview"), "preview", block=True)
    assert harness.entered.get(timeout=2) == "whole"
    harness.submit("old", owner_token("waveform-selection", scope="preview"), "preview", phase="region", block=True)
    assert harness.entered.get(timeout=2) == "old"
    harness.submit("new", owner_token("waveform-selection", 2, "preview"), "preview", phase="region")
    assert harness.scheduler.contexts["old"][1].cancelled.is_set()
    assert not harness.scheduler.contexts["whole"][1].cancelled.is_set()
    harness.release.set()
    results = harness.receive(3)
    assert results["old"]["error"]["code"] == "RequestCancelled"
    assert "result" in results["whole"] and "result" in results["new"]


def test_actual_region_copy_finishes_while_media_queue_is_full(region_case):
    service = region_case[0]
    entered, release = threading.Event(), threading.Event()
    output = OutputPipe()

    def dispatch(method, params):
        if method == "prepare_clip":
            entered.set()
            assert release.wait(10)
            return {"export": True}
        return service.preview(**params)

    scheduler = RequestScheduler(dispatch, output, desktop_worker.encode_response)
    try:
        scheduler.submit("slow", "prepare_clip", {}, 10)
        assert entered.wait(2)
        for index in range(32):
            scheduler.submit(f"queued-{index}", "prepare_clip", {}, 10)
        with pytest.raises(WorkerBusy):
            scheduler.submit("overflow", "prepare_clip", {}, 10)
        scheduler.submit("actual-region", "preview",
                         {"phase": "region", "file_id": 1, "source_identity": IDENTITY, "start": 0.125, "end": 2.75},
                         128, scheduling=owner_token("waveform-selection", scope="preview"))
        response = output.receive()
        assert response["id"] == "actual-region"
        assert response["result"]["duration"] == 2.625
        assert response["result"]["fileId"] == 1
        assert not release.is_set()
    finally:
        release.set()
        scheduler.finish()
    assert not scheduler.pending and not scheduler.contexts

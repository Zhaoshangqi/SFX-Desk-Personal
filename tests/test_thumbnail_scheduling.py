import pytest

from sfx_model_kit.request_context import RequestCancelled
from sfx_model_kit.request_scheduler import WorkerBusy
from test_request_scheduler_owners import owner_scheduler, owner_token


@pytest.mark.parametrize("method", ["waveform_thumbnail", "package_covers"])
def test_search_and_preview_bypass_blocked_thumbnail(owner_scheduler, method):
    harness = owner_scheduler()
    harness.submit("thumbnail", owner_token(scope="thumbnail"), method, block=True)
    assert harness.entered.get(timeout=2) == "thumbnail"
    harness.submit("search", owner_token(scope="search"))
    harness.submit("preview", owner_token(scope="preview"), "preview")
    assert set(harness.receive(2)) == {"search", "preview"}
    assert not harness.release.is_set()


def test_thumbnail_bypasses_blocked_media_and_has_bounded_queue(owner_scheduler):
    harness = owner_scheduler(max_lane_pending=1)
    harness.submit("preview", owner_token(scope="preview"), "preview", block=True)
    assert harness.entered.get(timeout=2) == "preview"
    harness.submit("thumbnail", owner_token(scope="thumbnail"), "waveform_thumbnail", block=True)
    assert harness.entered.get(timeout=2) == "thumbnail"
    harness.submit("queued", owner_token("other", scope="thumbnail"), "waveform_thumbnail")
    with pytest.raises(WorkerBusy):
        harness.submit("overflow", owner_token("third", scope="thumbnail"), "waveform_thumbnail")


def test_thumbnail_stale_cancellation_isolated_from_owners_and_preview(owner_scheduler):
    harness = owner_scheduler()
    harness.submit("old", owner_token("row-a", 1, "thumbnail"), "waveform_thumbnail", block=True)
    assert harness.entered.get(timeout=2) == "old"
    harness.submit("new", owner_token("row-a", 2, "thumbnail"), "waveform_thumbnail")
    harness.submit("other", owner_token("row-b", 1, "thumbnail"), "waveform_thumbnail")
    harness.submit("preview", owner_token("row-a", 1, "preview"), "preview")
    assert harness.receive()["preview"]["result"] == {"name": "preview"}
    harness.cancel("stale", owner_token("row-a", 1, "thumbnail"))
    assert harness.receive()["stale"]["result"]["status"] == "requested"
    assert not harness.scheduler.contexts["new"][1].cancelled.is_set()
    assert not harness.scheduler.contexts["other"][1].cancelled.is_set()
    with pytest.raises(RequestCancelled):
        harness.submit("replay", owner_token("row-a", 1, "thumbnail"), "waveform_thumbnail")
    harness.release.set()
    responses = harness.receive(3)
    assert responses["old"]["error"]["code"] == "RequestCancelled"
    assert "result" in responses["new"] and "result" in responses["other"]


@pytest.mark.parametrize("method,scope", [("preview", "thumbnail"), ("search", "thumbnail"),
                                         ("waveform_thumbnail", "preview"), ("waveform_thumbnail", "search"),
                                         ("package_covers", "preview"), ("package_covers", "search")])
def test_thumbnail_scope_rejects_mismatched_methods(owner_scheduler, method, scope):
    harness = owner_scheduler()
    with pytest.raises(ValueError, match="scope"):
        harness.submit("invalid", owner_token(scope=scope), method)
    assert not harness.calls

import json

import pytest

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.organization import search_options
from test_desktop_service import service
from test_desktop_store import fixture_store


@pytest.mark.parametrize("mode", ["neutral", "boost", "demote"])
def test_search_options_preserve_explicit_usage_mode_with_legacy_neutral(mode):
    legacy = {"query": "metal", "mode": "keyword", "sort": "relevance", "filters": {}}
    actual = search_options({**legacy, "personalizationMode": mode})
    assert actual == (legacy if mode == "neutral" else {**legacy, "personalizationMode": mode})


@pytest.mark.parametrize("mode", [None, True, 1, "popular", [], {}])
def test_invalid_usage_mode_is_rejected(mode):
    with pytest.raises(ValueError):
        search_options({"personalizationMode": mode})


def test_usage_mode_flows_through_search_snapshots_history_and_saved_search(service):
    original = service.search("door", mode="semantic")
    first = original["results"][0]["id"]
    service.organization.record_interaction([first], "export")
    neutral = service.search("door", mode="semantic", personalization_mode="neutral")
    assert neutral["results"] == original["results"]
    boosted = service.search("door", mode="semantic", personalization_mode="boost")
    assert boosted["personalizationPolicy"] == "usage-prior-v1"
    assert boosted["personalizationMode"] == "boost"
    assert boosted["results"][0]["score"] > original["results"][0]["score"]
    assert boosted["results"][0]["semanticScore"] == original["results"][0]["semanticScore"]
    assert service.search(session_id=boosted["sessionId"])["results"] == boosted["results"]
    with pytest.raises(ValueError, match="分页"):
        service.search(session_id=boosted["sessionId"], personalization_mode="boost")
    options = {"query": "door", "mode": "semantic", "filters": {}, "sort": "relevance", "personalizationMode": "boost"}
    service.organization.save_search("boosted", options)
    service.history.flush(timeout=3)
    with connect(service.database) as connection:
        saved = json.loads(connection.execute("SELECT options_json FROM saved_searches WHERE name='boosted'").fetchone()[0])
        history = [json.loads(row[0]) for row in connection.execute("SELECT options_json FROM user_search_history")]
    assert saved == options
    assert options in history
    named = service.search("door", mode="semantic", sort="name")
    assert service.search("door", mode="semantic", sort="name", personalization_mode="boost")["results"] == named["results"]


def test_search_history_tables_commit_atomically(service):
    with connect(service.database) as connection:
        connection.execute("CREATE TRIGGER reject_history BEFORE INSERT ON user_search_history BEGIN SELECT RAISE(ABORT, 'history failure'); END")
    result = service.search("atomic", mode="keyword")
    service.history.flush(timeout=3)
    receipt = service.history.receipt(result["historyReceipt"]["receiptId"])
    assert receipt["state"] == "failed" and "history failure" in receipt["error"]
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM search_history WHERE query='atomic'").fetchone()[0] == 0

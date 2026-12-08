import pytest

from sfx_model_kit.search_sessions import SearchSessions


def test_prepared_snapshot_does_not_publish_or_evict_until_accepted():
    sessions = SearchSessions(max_sessions=1)
    previous = sessions.put([(1, 1.0)], {}, {}, {"query": "old"})
    prepared = sessions.prepare([(2, 0.5)], {}, {}, {"query": "new"})
    assert list(sessions.snapshots) == [previous.token]
    assert not prepared.rows.flags.writeable
    published = sessions.publish(prepared, {"historyReceipt": {"receiptId": "accepted"}})
    assert list(sessions.snapshots) == [published.token]
    assert published.metadata["query"] == "new"
    assert published.metadata["historyReceipt"]["receiptId"] == "accepted"


def test_prepare_rejects_capacity_without_invalidating_existing_snapshot():
    sessions = SearchSessions(max_rows=1)
    previous = sessions.put([(1, 1.0)], {}, {}, {})
    with pytest.raises(ValueError, match="容量"):
        sessions.prepare([(2, 0.5), (3, 0.4)], {}, {}, {})
    assert list(sessions.snapshots) == [previous.token]


def test_prepared_snapshot_is_accessible_only_after_publication():
    sessions = SearchSessions()
    prepared = sessions.prepare([(1, None)], {}, {}, {})
    with pytest.raises(ValueError, match="快照"):
        sessions.get(prepared.token)
    published = sessions.publish(prepared)
    assert sessions.get(published.token) is published

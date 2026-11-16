import sqlite3

import pytest

from sfx_model_kit import index_compaction
from test_index_compaction import store
from test_vector_search_contract import catalog


def test_compaction_yields_before_copy_and_publication(store):
    database, root = store
    calls = []
    result = index_compaction.compact_library(database, root, "library", min_generations=2,
                                            background_checkpoint=lambda: calls.append(True))
    assert result["state"] == "completed"
    assert len(calls) >= 3


def test_background_cancel_keeps_old_active_generations(store):
    database, root = store

    class Cancelled(Exception):
        pass

    def cancel():
        raise Cancelled()

    with pytest.raises(Cancelled):
        index_compaction.compact_library(database, root, "library", min_generations=2, background_checkpoint=cancel)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 2


def test_tier_bounds_exclude_other_sizes(store):
    database, root = store
    result = index_compaction.compact_library(database, root, "library", min_generations=2,
                                            min_source_rows=5, max_source_rows=4096)
    assert result["state"] == "not_needed"


def test_idle_maintenance_is_throttled_and_bounded(store, monkeypatch):
    from sfx_model_kit.index_maintenance import IncrementalMaintenance

    database, root = store
    maintenance = IncrementalMaintenance(database, root, check_every=2)
    assert maintenance.step("library", lambda: None)["state"] == "not_needed"
    assert maintenance.step("library", lambda: None)["state"] == "deferred"


def test_maintenance_failure_keeps_scan_running_and_backs_off(store, monkeypatch):
    from sfx_model_kit.index_maintenance import IncrementalMaintenance

    database, root = store
    maintenance = IncrementalMaintenance(database, root, check_every=1)

    def broken(*args, **kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr(maintenance, "_step", broken)
    assert maintenance.step("library", lambda: None)["state"] == "deferred_error"
    assert maintenance.step("library", lambda: None)["state"] == "deferred"

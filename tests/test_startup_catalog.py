import importlib
import json
import sqlite3
import time
import uuid
from contextlib import closing

import pytest

from sfx_model_kit.catalog_search_revision import trusted_search_revision
from sfx_model_kit.desktop_store import connect, digest
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_tree import catalog_read
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_sessions import add_catalog


KEY = "startup_catalog_v1"


def producer():
    specification = importlib.util.find_spec("sfx_model_kit.startup_catalog")
    assert specification is not None, "startup cache producer is required"
    return importlib.import_module(specification.name)


def cached(service):
    with connect(service.database) as connection:
        row = connection.execute("SELECT value_json FROM app_settings WHERE key=?", (KEY,)).fetchone()
    return None if row is None else json.loads(row[0])


def workspace(service, selected):
    group_id = str(uuid.uuid4())
    state = {"version": 1, "activeId": group_id,
             "workspaces": [{"id": group_id, "name": "合成工作区", "libraryIds": sorted(selected)}]}
    raw = json.dumps(state, ensure_ascii=False, indent=2)
    with connect(service.database) as connection:
        connection.execute("INSERT INTO app_settings VALUES('library_workspaces_v1',?,'audit') "
                           "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json", (raw,))
    return raw


def options(filters=None):
    return {"query": "", "mode": "hybrid", "sort": "relevance", "filters": {} if filters is None else filters}


def binding(service, filters=None):
    with catalog_read(service.database) as connection:
        return producer().capture(connection, options(filters), limit=200, offset=0, has_parent=False)


def test_blank_first_page_publishes_exact_bounded_public_contract(service, fixture_store):
    _, source = fixture_store
    before = {path.name: digest(path) for path in source.iterdir()}
    add_catalog(service, 220)
    result = service.search()
    payload = cached(service)
    assert payload is not None
    assert set(payload) == {"version", "revision", "schemaVersion", "workspaceSettings", "results", "total"}
    assert payload["version"] == 1
    assert payload["workspaceSettings"] is None
    assert payload["results"] == result["results"]
    assert len(payload["results"]) == 200
    assert payload["total"] == result["total"] == 223
    with catalog_read(service.database) as connection:
        revision, schema = trusted_search_revision(connection)
    assert payload["revision"] == revision.hex().upper()
    assert payload["schemaVersion"] == schema
    assert len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) <= 2 * 1024 * 1024
    assert before == {path.name: digest(path) for path in source.iterdir()}


@pytest.mark.parametrize("selected", ["existing", "empty"])
def test_current_workspace_requires_exact_scope_and_raw_settings(service, selected):
    with connect(service.database) as connection:
        library = connection.execute("SELECT id FROM libraries LIMIT 1").fetchone()[0]
    ids = [library] if selected == "existing" else []
    raw = workspace(service, ids)
    service.search()
    assert cached(service) is None
    result = service.search(filters={"libraryIds": ids})
    payload = cached(service)
    assert payload is not None
    assert payload["workspaceSettings"] == raw
    assert payload["results"] == result["results"]
    assert payload["total"] == (3 if ids else 0)


@pytest.mark.parametrize("arguments", [
    {"query": "metal", "mode": "keyword"}, {"offset": 1}, {"limit": 199}, {"limit": 500},
    {"sort": "random"}, {"sort": "duration"}, {"filters": {"favorite": True}},
    {"filters": {"libraryIds": []}}, {"personalization_mode": "boost"},
])
def test_non_startup_requests_do_not_publish(service, arguments):
    service.search(**arguments)
    assert cached(service) is None


def test_reference_parent_and_existing_snapshot_do_not_publish(service):
    first = service.search("metal", mode="keyword")
    service.search(session_id=first["sessionId"])
    service.search(within_session=first["sessionId"])
    service.search(mode="audio", reference_id=first["results"][0]["id"])
    assert cached(service) is None


@pytest.mark.parametrize("mutation", [
    "UPDATE audio_details SET description='changed' WHERE file_id=1",
    "DELETE FROM audio_details WHERE file_id=1",
    "DELETE FROM audio_files WHERE id=1",
    "UPDATE audio_files SET available=0 WHERE id=1",
    "UPDATE audio_details SET metadata_json='{\"is_primary\":false}' WHERE file_id=1",
])
def test_metadata_deletion_and_availability_changes_invalidate_saved_revision(service, mutation):
    service.search()
    payload = cached(service)
    assert payload is not None
    with connect(service.database) as connection:
        connection.execute(mutation)
    with catalog_read(service.database) as connection:
        assert payload["revision"] != trusted_search_revision(connection)[0].hex().upper()
    result = service.search()
    assert cached(service)["results"] == result["results"]
    assert cached(service)["revision"] != payload["revision"]


@pytest.mark.parametrize("change", ["revision", "workspace", "schema"])
def test_write_transaction_rejects_original_snapshot_after_concurrent_change(service, monkeypatch, change):
    module = producer()
    original = module.publish
    writes = []

    def changed(database, captured, result):
        if change == "workspace":
            workspace(service, [])
        else:
            with connect(database) as connection:
                connection.execute("UPDATE audio_details SET description='newer' WHERE file_id=1" if change == "revision"
                                   else "CREATE TABLE unrelated_new_schema(value)")
        writes.append(original(database, captured, result))

    monkeypatch.setattr(module, "publish", changed)
    result = service.search()
    assert result["total"] == 3
    assert writes == [False]
    assert cached(service) is None


def test_revision_must_be_from_original_search_not_later_page_hydration(service, monkeypatch):
    original = service._search_page

    def hydrate(*arguments, **keywords):
        with connect(service.database) as connection:
            connection.execute("UPDATE audio_details SET description='after original snapshot' WHERE file_id=1")
        return original(*arguments, **keywords)

    monkeypatch.setattr(service, "_search_page", hydrate)
    result = service.search()
    assert result["total"] == 3
    assert cached(service) is None


@pytest.mark.parametrize("mutation", [
    "DROP TRIGGER catalog_search_details_update",
    "INSERT INTO schema_migrations VALUES(9,'future')",
    "CREATE TABLE foreign_schema(value)",
    "CREATE TRIGGER nonstandard_cache_write AFTER UPDATE ON app_settings BEGIN SELECT 1; END",
])
def test_unknown_or_nonstandard_schema_does_not_publish(service, mutation):
    with connect(service.database) as connection:
        connection.execute(mutation)
    assert service.search()["total"] == 3
    assert cached(service) is None


@pytest.mark.parametrize("raw", ['{}', 'null', '{', '"wrong"'])
def test_corrupt_workspace_does_not_fail_search_or_publish_global_cache(service, raw):
    with connect(service.database) as connection:
        connection.execute("INSERT INTO app_settings VALUES('library_workspaces_v1',?,'audit')", (raw,))
    assert service.search()["total"] == 3
    assert cached(service) is None


@pytest.mark.parametrize("failure", [OSError("disk unavailable"), sqlite3.OperationalError("database is locked"), RuntimeError("cache unavailable")])
def test_cache_write_failure_does_not_fail_search(service, monkeypatch, failure):
    module = producer()

    def fail(*arguments, **keywords):
        raise failure

    monkeypatch.setattr(module, "_publish", fail)
    assert service.search()["total"] == 3
    assert cached(service) is None


def test_cache_failure_does_not_swallow_cancellation(service, monkeypatch):
    module = producer()

    def cancel(*arguments, **keywords):
        raise RequestCancelled()

    monkeypatch.setattr(module, "_publish", cancel)
    with pytest.raises(RequestCancelled):
        service.search()


def test_utf8_limit_rejects_large_payload_without_replacing_previous_cache(service):
    result = service.search()
    before = cached(service)
    assert before is not None
    result["results"][0]["description"] = "中" * 750000
    assert producer().publish(service.database, binding(service), result) is False
    assert cached(service) == before


@pytest.mark.parametrize("damage", ["short", "extra", "total", "inexact", "nonfinite"])
def test_incomplete_or_invalid_page_does_not_publish(service, damage):
    result = service.search(limit=199)
    if damage == "short":
        result["results"].pop()
    elif damage == "extra":
        result["results"] *= 100
    elif damage == "total":
        result["total"] = -1
    elif damage == "inexact":
        result["totalIsExact"] = False
    else:
        result["results"][0]["score"] = float("nan")
    assert producer().publish(service.database, binding(service), result) is False
    assert cached(service) is None


def test_derived_cache_publication_is_cancellable_and_does_not_commit_request(service):
    result = service.search(limit=199)
    captured = binding(service)
    context = RequestContext()
    with request_context(context):
        assert producer().publish(service.database, captured, result)
        assert not context.committed
        context.cancel()
        with pytest.raises(RequestCancelled):
            producer().publish(service.database, captured, result)


def test_busy_writer_skips_cache_without_failing_search(service):
    result = service.search(limit=199)
    captured = binding(service)
    assert captured is not None
    with closing(sqlite3.connect(service.database)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        assert producer().publish(service.database, captured, result) is False
        assert time.monotonic() - started < 1
        writer.rollback()
    assert cached(service) is None


@pytest.mark.parametrize("scope", ["global", "existing", "empty"])
@pytest.mark.parametrize("vectors", [False, True])
def test_startup_warmup_seeds_current_page_after_restoring_old_node_without_history_changes(service, monkeypatch, scope, vectors):
    first = service.search(limit=199)
    node_id = str(uuid.uuid4())
    service.save_search_node(node_id, first["sessionId"])
    add_catalog(service, 4)
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_details SET metadata_json='{\"is_primary\":false}' WHERE file_id=1")
        connection.execute("UPDATE audio_files SET file_name='Straße.wav' WHERE id=2")
        connection.execute("UPDATE audio_files SET file_name='STRASSE.wav' WHERE id=3")
        library = connection.execute("SELECT id FROM libraries LIMIT 1").fetchone()[0]
        if not vectors:
            connection.execute("DELETE FROM vector_rows")
    filters = {} if scope == "global" else {"libraryIds": [library] if scope == "existing" else []}
    raw = None if scope == "global" else workspace(service, filters["libraryIds"])
    expected = service.search(limit=199, filters=filters)
    restored = service.search(tree_node_id=node_id)
    assert restored["total"] == 3
    assert cached(service) is None
    nodes = service.list_search_nodes()
    sessions = list(service.search_sessions.snapshots)
    history = service.history.status(receipt_ids=[])

    def unavailable(*arguments, **keywords):
        raise RuntimeError("No model or source access for cache seeding")

    monkeypatch.setattr(service, "models", unavailable)
    monkeypatch.setattr(service, "translate", unavailable)
    monkeypatch.setattr(service, "search", unavailable)
    service.start_search_warmup(delay_seconds=0)
    deadline = time.monotonic() + 5
    while service.search_warmup.status()["alive"] and time.monotonic() < deadline:
        time.sleep(.01)
    assert not service.search_warmup.status()["alive"]
    payload = cached(service)
    assert payload is not None
    assert payload["results"] == expected["results"]
    assert payload["total"] == expected["total"]
    assert payload["workspaceSettings"] == raw
    assert service.list_search_nodes() == nodes
    assert list(service.search_sessions.snapshots) == sessions
    assert service.history.status(receipt_ids=[]) == history
    assert not service.search_warmup._context.committed


def test_seed_skips_existing_current_cache_without_catalog_scan(service, monkeypatch):
    service.search()
    before = cached(service)

    def forbidden(*arguments, **keywords):
        pytest.fail("Valid startup cache must not rescan the catalog")

    monkeypatch.setattr(service.primary_eligibility_cache, "eligible_ids", forbidden)
    assert producer().seed(service) is False
    assert cached(service) == before


def test_seed_rejects_revision_change_before_final_publication(service, monkeypatch):
    module = producer()
    original = module.publish
    writes = []

    def changed(database, captured, result):
        with connect(database) as connection:
            connection.execute("UPDATE audio_details SET description='newer' WHERE file_id=1")
        writes.append(original(database, captured, result))
        return writes[-1]

    monkeypatch.setattr(module, "publish", changed)
    assert module.seed(service) is False
    assert writes == [False]
    assert cached(service) is None


def test_seed_cancellation_does_not_publish_or_commit(service, monkeypatch):
    context = RequestContext()
    original = service._record

    def cancelled(*arguments, **keywords):
        context.cancel()
        return original(*arguments, **keywords)

    monkeypatch.setattr(service, "_record", cancelled)
    with request_context(context), pytest.raises(RequestCancelled):
        producer().seed(service)
    assert not context.committed
    assert cached(service) is None

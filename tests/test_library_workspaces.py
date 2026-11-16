import copy
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from sfx_model_kit.desktop_store import connect
from sfx_model_kit.desktop_worker import serve
from sfx_model_kit.organization import search_options
from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_service import service
from test_desktop_store import fixture_store


@pytest.fixture
def libraries(service):
    with connect(service.database) as connection:
        original = connection.execute("SELECT id FROM libraries").fetchone()[0]
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('second','Second','E:/fixture-second','now','now')")
        connection.execute("UPDATE audio_files SET library_id='second' WHERE file_name='wind.wav'")
    return original, "second"


def test_workspace_crud_persists_in_settings_and_never_changes_snapshot(service, libraries):
    assert service.list_workspaces() == {"workspaces": [], "activeId": None}
    with connect(service.database) as connection:
        schema = [tuple(row) for row in connection.execute("SELECT * FROM schema_migrations")]
        catalog = [tuple(row) for row in connection.execute("SELECT * FROM audio_files")]
        connection.execute("INSERT INTO app_settings VALUES('unrelated','true','now')")
    original = service.search(limit=1)
    snapshot = service.search_sessions.get(original["sessionId"])
    frozen = (snapshot.rows.tobytes(), copy.deepcopy(snapshot.executed_options))
    created = service.save_workspace(name="  Foley  ", library_ids=[libraries[1], libraries[0], libraries[1]])
    assert created["activeId"] is None
    group = created["workspaces"][0]
    assert group["name"] == "Foley"
    assert group["libraryIds"] == sorted(libraries)
    assert service.select_workspace(workspace_id=group["id"]) == {"workspaces": [group], "activeId": group["id"]}
    from sfx_model_kit.library_workspaces import LibraryWorkspaces
    assert LibraryWorkspaces(service.database).list() == service.list_workspaces()
    assert service.save_workspace(id=group["id"], name="Empty", library_ids=[]) == {"workspaces": [{**group, "name": "Empty", "libraryIds": []}], "activeId": group["id"]}
    assert service.search()["total"] == original["total"]
    assert service.search(filters={"libraryIds": []})["total"] == 0
    assert (snapshot.rows.tobytes(), snapshot.executed_options) == frozen
    assert service.search(session_id=original["sessionId"])["total"] == original["total"]
    assert service.select_workspace(workspace_id=None)["activeId"] is None
    service.select_workspace(workspace_id=group["id"])
    assert service.delete_workspace(workspace_id=group["id"]) == {"workspaces": [], "activeId": None}
    assert service.list_workspaces() == {"workspaces": [], "activeId": None}
    with connect(service.database) as connection:
        assert [tuple(row) for row in connection.execute("SELECT * FROM schema_migrations")] == schema
        assert [tuple(row) for row in connection.execute("SELECT * FROM audio_files")] == catalog
        assert connection.execute("SELECT value_json FROM app_settings WHERE key='unrelated'").fetchone()[0] == "true"


@pytest.mark.parametrize("arguments", [
    {"name": ""}, {"name": "  "}, {"name": "a" * 121}, {"name": "a\0b"},
    {"name": None}, {"library_ids": ["missing"]}, {"library_ids": None},
    {"library_ids": [1]}, {"library_ids": [True]}, {"library_ids": [""]},
    {"library_ids": [" space "]}, {"library_ids": "not-array"},
    {"id": "missing"}, {"id": ""},
])
def test_invalid_workspace_save_is_atomic(service, libraries, arguments):
    service.save_workspace(name="Kept", library_ids=list(libraries))
    before = service.list_workspaces()
    with pytest.raises(ValueError):
        service.save_workspace(**{"name": "Changed", "library_ids": [], **arguments})
    assert service.list_workspaces() == before


@pytest.mark.parametrize("method", ["select_workspace", "delete_workspace"])
def test_unknown_workspace_id_does_not_clear_active(service, libraries, method):
    group = service.save_workspace(name="Kept", library_ids=list(libraries))["workspaces"][0]
    before = service.select_workspace(workspace_id=group["id"])
    with pytest.raises(ValueError):
        getattr(service, method)(workspace_id="missing")
    assert service.list_workspaces() == before


def test_concurrent_independent_workspace_writers_do_not_lose_updates(service):
    from sfx_model_kit.library_workspaces import LibraryWorkspaces
    barrier = threading.Barrier(6)

    def save(index):
        store = LibraryWorkspaces(service.database)
        barrier.wait(timeout=5)
        return store.save(name=f"Group {index}", library_ids=[])

    with ThreadPoolExecutor(max_workers=6) as executor:
        groups = list(executor.map(save, range(6)))
    assert {item["id"] for item in service.list_workspaces()["workspaces"]} == {item["id"] for result in groups for item in result["workspaces"]}


def test_settings_corruption_and_deleted_libraries_fail_closed(service, libraries):
    from sfx_model_kit.library_workspaces import SETTINGS_KEY
    group = service.save_workspace(name="Kept", library_ids=list(libraries))["workspaces"][0]
    selected = service.select_workspace(workspace_id=group["id"])
    with connect(service.database) as connection:
        connection.execute("DELETE FROM libraries WHERE id='second'")
    assert service.list_workspaces() == selected
    with pytest.raises(ValueError):
        service.select_workspace(workspace_id=group["id"])
    assert service.select_workspace(workspace_id=None) == {**selected, "activeId": None}
    service.delete_workspace(workspace_id=group["id"])
    with connect(service.database) as connection:
        connection.execute("UPDATE app_settings SET value_json='not-json' WHERE key=?", (SETTINGS_KEY,))
    with pytest.raises(ValueError):
        service.list_workspaces()
    with pytest.raises(ValueError):
        service.save_workspace(name="Must not overwrite corruption", library_ids=[])


def test_multilibrary_filter_intersection_canonical_options_and_saved_search(service, libraries):
    supplied = {"libraryIds": [libraries[1], libraries[0], libraries[1]]}
    expected = {"libraryIds": sorted(libraries)}
    result = service.search(filters=supplied)
    assert result["total"] == 3
    assert service.search_sessions.get(result["sessionId"]).executed_options["filters"] == expected
    assert supplied["libraryIds"] == [libraries[1], libraries[0], libraries[1]]
    assert service.search(filters={"libraryIds": [libraries[0]], "libraryId": libraries[1]})["total"] == 0
    assert service.search(filters={"libraryIds": [libraries[1]], "libraryId": libraries[1]})["total"] == 1
    saved = service.organization.save_search("Group search", {"filters": supplied})
    assert saved["options"]["filters"] == expected
    assert search_options({"filters": supplied}) == search_options({"filters": expected})


@pytest.mark.parametrize("value", [None, "second", [1], [""], ["unknown"], ["second", "unknown"]])
def test_invalid_search_library_scope_rejected_before_inference(service, value):
    service.models = lambda: pytest.fail("Invalid scope must not infer")
    with pytest.raises(ValueError):
        service.search("door", mode="semantic", filters={"libraryIds": value})
    with pytest.raises(ValueError):
        service.organization.save_search("Invalid", {"filters": {"libraryIds": value}})


def test_refinement_applies_library_scope_to_full_parent(service, libraries):
    parent = service.search(limit=1)
    assert service.search(mode="keyword", within_session=parent["sessionId"], filters={"libraryIds": [libraries[1]]})["total"] == 1
    assert service.search(mode="keyword", within_session=parent["sessionId"], filters={"libraryIds": []})["total"] == 0


@pytest.mark.parametrize("method,lane", [("list_workspaces", "status"), ("save_workspace", "maintenance"),
    ("delete_workspace", "maintenance"), ("select_workspace", "maintenance"), ("search_result_facets", "query")])
def test_workspace_and_facet_worker_registration(method, lane):
    assert METHOD_LANES.get(method) == lane


def test_workspace_api_is_available_through_worker_protocol(service):
    output = io.StringIO()
    payload = {"version": 1, "id": "workspaces", "method": "list_workspaces", "params": {}}
    serve(io.BytesIO((json.dumps(payload) + "\n").encode()), output, service)
    assert json.loads(output.getvalue())["result"] == {"workspaces": [], "activeId": None}
    assert service.health()["capabilities"] == {"libraryWorkspaces": 1, "searchResultFacets": 1}


def test_every_workspace_mutation_dispatch_returns_transaction_state(service):
    created = service.dispatch("save_workspace", {"name": "RPC group", "library_ids": []})
    group_id = created["workspaces"][0]["id"]
    assert created["activeId"] is None
    selected = service.dispatch("select_workspace", {"workspace_id": group_id})
    assert selected == {"workspaces": created["workspaces"], "activeId": group_id}
    updated = service.dispatch("save_workspace", {"id": group_id, "name": "Renamed", "library_ids": []})
    assert updated == {"workspaces": [{"id": group_id, "name": "Renamed", "libraryIds": []}], "activeId": group_id}
    assert service.dispatch("delete_workspace", {"workspace_id": group_id}) == {"workspaces": [], "activeId": None}


def test_bounded_ids_and_corrupt_active_state_are_rejected(service, libraries):
    from sfx_model_kit.library_workspaces import SETTINGS_KEY
    for values in ([libraries[0]] * 501, ["x" * 201], [{"id": libraries[0]}]):
        with pytest.raises(ValueError):
            service.save_workspace(name="Invalid", library_ids=values)
        with pytest.raises(ValueError):
            service.search(filters={"libraryIds": values})
    created = service.save_workspace(name="Kept", library_ids=[])
    with connect(service.database) as connection:
        state = {"version": 1, **created, "activeId": "00000000-0000-0000-0000-000000000000"}
        connection.execute("UPDATE app_settings SET value_json=? WHERE key=?", (json.dumps(state), SETTINGS_KEY))
    with pytest.raises(ValueError):
        service.list_workspaces()


def test_first_workspace_read_only_accesses_settings_and_library_ids(service, libraries, monkeypatch):
    import sqlite3
    from contextlib import contextmanager
    from sfx_model_kit import library_workspaces
    expected = service.save_workspace(name="Cheap", library_ids=list(libraries))
    original_read = library_workspaces.catalog_read

    @contextmanager
    def restricted_read(database):
        with original_read(database) as connection:
            def authorize(action, table, column, database_name, trigger):
                if action == sqlite3.SQLITE_READ and database_name == "main" and table != "app_settings":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            connection.set_authorizer(authorize)
            yield connection

    monkeypatch.setattr(library_workspaces, "catalog_read", restricted_read)
    assert service.list_workspaces() == expected


def test_multilibrary_scope_reaches_hybrid_lexical_ranker(service, libraries, monkeypatch):
    observed = []
    original = service.semantic_text_index.search

    def lexical(connection, expression, library_ids=None):
        observed.append(library_ids)
        return original(connection, expression, library_ids)

    monkeypatch.setattr(service.semantic_text_index, "search", lexical)
    result = service.search("wind", mode="hybrid", filters={"libraryIds": [libraries[1]]})
    assert observed == [{libraries[1]}]
    assert all(item["libraryId"] == libraries[1] for item in result["results"])
    result = service.search("wind", mode="hybrid", filters={"libraryIds": [libraries[0]], "libraryId": libraries[1]})
    assert observed[-1] == set()
    assert result["total"] == 0


def test_missing_library_in_another_group_does_not_block_save_or_repair(service, libraries):
    broken = service.save_workspace(name="Broken", library_ids=["second"])["workspaces"][0]
    service.select_workspace(workspace_id=broken["id"])
    with connect(service.database) as connection:
        connection.execute("DELETE FROM libraries WHERE id='second'")
    saved = service.save_workspace(name="Good", library_ids=[libraries[0]])
    assert saved["workspaces"][0] == broken
    assert saved["activeId"] == broken["id"]
    good = saved["workspaces"][1]
    assert service.save_workspace(id=good["id"], name="Renamed", library_ids=[])["workspaces"][0] == broken
    with pytest.raises(ValueError):
        service.save_workspace(id=broken["id"], name="Still broken", library_ids=["second"])
    repaired = service.save_workspace(id=broken["id"], name="Repaired", library_ids=[libraries[0]])
    assert repaired["workspaces"][0] == {"id": broken["id"], "name": "Repaired", "libraryIds": [libraries[0]]}


def test_missing_group_does_not_block_selecting_good_group_or_all_libraries(service, libraries):
    broken = service.save_workspace(name="Broken", library_ids=["second"])["workspaces"][0]
    saved = service.save_workspace(name="Good", library_ids=[libraries[0]])
    good = saved["workspaces"][1]
    service.select_workspace(workspace_id=broken["id"])
    with connect(service.database) as connection:
        connection.execute("DELETE FROM libraries WHERE id='second'")
    selected = service.select_workspace(workspace_id=good["id"])
    assert selected == {"workspaces": saved["workspaces"], "activeId": good["id"]}
    with pytest.raises(ValueError):
        service.select_workspace(workspace_id=broken["id"])
    assert service.list_workspaces() == selected
    assert service.select_workspace(workspace_id=None) == {**selected, "activeId": None}
    assert service.search()["total"] == 2
    with pytest.raises(ValueError):
        service.search(filters={"libraryIds": broken["libraryIds"]})

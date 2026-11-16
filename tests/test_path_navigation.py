import json
import ntpath
import os
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, put_details
from sfx_model_kit.organization import validate_filters
from sfx_model_kit.personal_backup import checksum


ROOT = r"Z:\音效库"
UNC_ROOT = r"\\server\Shared SFX"
ENTRIES = [
    ("win", ROOT, 1),
    ("win", ROOT + r"\foo", 1),
    ("win", ROOT + r"\foo\deep", 1),
    ("win", ROOT + r"\foobar", 1),
    ("win", ROOT + r"\100%_", 1),
    ("win", ROOT + r"\100AB", 1),
    ("win", ROOT + r"\Étage\门", 1),
    ("win", ROOT + r"\FOO\deep\最深", 0),
    ("win", ROOT + r"-outside\leak", 1),
    ("unc", UNC_ROOT, 1),
    ("unc", UNC_ROOT + r"\子库\Under_score%\deep", 1),
]


class PathRuntime:
    def embed_text(self, query):
        embedding = np.zeros((1, 512), dtype=np.float32)
        embedding[0, 0] = 1
        return embedding


@pytest.fixture
def make_path_service(tmp_path, path_database_template):
    instances = []

    def create(name="source", entries=None, root=ROOT):
        data = tmp_path / name
        data.mkdir()
        shutil.copyfile(path_database_template, data / "app.sqlite3")
        service = DesktopService(data, tmp_path / "models")
        service.runtime = PathRuntime()
        instances.append(service)
        selected = ENTRIES if entries is None else entries
        with connect(service.database) as connection:
            connection.executemany(
                "INSERT INTO libraries VALUES(?,?,?,'offline',999,0,'now','now')",
                [("win", "Library display name", root), ("unc", "Network", UNC_ROOT), ("empty", "Empty", "Y:\\")],
            )
            for file_id, (library_id, parent, available) in enumerate(selected, 1):
                file_name = f"door-{file_id}.wav"
                connection.execute(
                    "INSERT INTO audio_files VALUES(?,?,?,?,?,'wav',?,120,0,?,'now')",
                    (file_id, library_id, ntpath.join(parent, file_name), file_name, file_name[:-4], parent, available),
                )
                if file_id % 2:
                    put_details(connection, file_id, {"description": "door"})
            for library_id in {entry[0] for entry in selected}:
                file_ids = [position for position, entry in enumerate(selected, 1) if entry[0] == library_id]
                matrix_path = data / f"{library_id}.bin"
                matrix = np.zeros((len(file_ids), 512), dtype="<f4")
                matrix[:, 0] = 1
                matrix.tofile(matrix_path)
                connection.execute(
                    "INSERT INTO vector_generations VALUES(?,?,'clap-lora-v3',512,'active',?,?,NULL,'now','now')",
                    (library_id, library_id, len(file_ids), str(matrix_path)),
                )
                connection.executemany("INSERT INTO vector_rows VALUES(?,?,?)", [(library_id, position, file_id) for position, file_id in enumerate(file_ids)])
        return service

    yield create
    for instance in instances:
        instance.matrices.clear()
        instance.close()


@pytest.fixture(scope="module")
def path_database_template(tmp_path_factory):
    data = tmp_path_factory.mktemp("path-schema")
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.execute("PRAGMA synchronous=OFF")
        migration = Path(__file__).parents[1] / "desktop/src-tauri/src/db/migrations/0001_initial.sql"
        connection.executescript(migration.read_text())
    service = DesktopService(data, data / "models")
    service.close()
    return service.database


@pytest.fixture
def path_service(make_path_service):
    return make_path_service()


def browse(service, library_id="win", parent_path=None):
    params = {"library_id": library_id}
    if parent_path is not None:
        params["parent_path"] = parent_path
    return service.dispatch("browse_paths", params)


def test_browse_returns_only_database_root_with_recursive_index_count(path_service):
    assert browse(path_service) == {
        "nodes": [{"path": ROOT, "name": "音效库", "count": 8, "hasChildren": True}],
        "parentPath": None,
    }


def test_browse_expands_one_level_and_counts_offline_descendants(path_service):
    result = browse(path_service, parent_path=ROOT)
    assert result["parentPath"] == ROOT
    assert [(node["name"].lower(), node["count"], node["hasChildren"]) for node in result["nodes"]] == [
        ("100%_", 1, False), ("100ab", 1, False), ("foo", 3, True), ("foobar", 1, False), ("étage", 1, True),
    ]
    assert all(ntpath.dirname(node["path"]) == ROOT for node in result["nodes"])
    child = browse(path_service, parent_path=ROOT.lower() + "\\fOo\\")
    assert child["parentPath"].lower() == (ROOT + r"\foo").lower()
    assert len(child["nodes"]) == 1
    assert child["nodes"][0]["name"] == "deep"
    assert child["nodes"][0]["count"] == 2
    assert child["nodes"][0]["hasChildren"] is True
    leaf = browse(path_service, parent_path=ROOT + r"\foo\deep\最深")
    assert leaf["nodes"] == []


def test_browse_empty_drive_root_and_direct_files_have_no_child_folders(path_service):
    assert browse(path_service, "empty") == {
        "nodes": [{"path": "Y:\\", "name": "Y:\\", "count": 0, "hasChildren": False}], "parentPath": None,
    }
    assert browse(path_service, "empty", "y:/") == {"nodes": [], "parentPath": "Y:\\"}
    assert browse(path_service, parent_path=ROOT + r"\100%_")["nodes"] == []


def test_browse_preserves_unc_and_unicode_paths(path_service):
    root = browse(path_service, "unc")["nodes"][0]
    assert root == {"path": UNC_ROOT, "name": "Shared SFX", "count": 2, "hasChildren": True}
    result = browse(path_service, "unc", "//SERVER/SHARED SFX/子库/")
    assert result == {
        "nodes": [{"path": UNC_ROOT + r"\子库\Under_score%", "name": "Under_score%", "count": 1, "hasChildren": True}],
        "parentPath": UNC_ROOT + r"\子库",
    }


@pytest.mark.parametrize("parent", [
    "", "relative", "Z:relative", "Z:", "\\foo", ROOT + "-outside", ROOT + r"\absent",
    ROOT + r"\foo\..", ROOT + r"\.\foo", ROOT + "\0", ROOT + r"\door-1.wav", UNC_ROOT, 7, [],
])
def test_browse_invalid_or_unindexed_parent_fails_closed(path_service, parent):
    with pytest.raises(ValueError):
        path_service.dispatch("browse_paths", {"library_id": "win", "parent_path": parent})


@pytest.mark.parametrize("library_id", ["missing", "", None, 3, [], "win\0"])
def test_browse_requires_existing_library(path_service, library_id):
    with pytest.raises(ValueError):
        browse(path_service, library_id)


def test_browse_only_reads_index_without_source_filesystem_probes(path_service, monkeypatch):
    before = path_service.database.read_bytes()

    def forbidden(*args, **kwargs):
        raise AssertionError("Path navigation must not inspect the filesystem")

    with monkeypatch.context() as guarded:
        for method in ("stat", "resolve", "exists", "is_dir", "iterdir", "glob", "rglob", "open"):
            guarded.setattr(Path, method, forbidden)
        for method in ("stat", "scandir", "listdir", "walk"):
            guarded.setattr(os, method, forbidden)
        assert browse(path_service)["nodes"][0]["count"] == 8
        assert browse(path_service, "unc", UNC_ROOT)["nodes"][0]["name"] == "子库"
        where, params = path_service._filters({"libraryId": "win", "pathPrefix": ROOT + r"\foo"})
        with connect(path_service.database) as connection:
            assert {row[0] for row in connection.execute("SELECT a.id FROM audio_files a WHERE " + where, params)} == {2, 3}
    assert path_service.database.read_bytes() == before


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize("prefix,expected", [
    (ROOT + r"\foo", {2, 3}),
    (ROOT.lower() + "\\FOO\\", {2, 3}),
    (ROOT.replace("\\", "/") + "/foo/", {2, 3}),
    (ROOT + r"\foobar", {4}),
    (ROOT + r"\100%_", {5}),
    (ROOT + r"\étage", {7}),
    (ROOT + "\\", set(range(1, 8))),
    (ROOT + "-outside", set()),
    (ROOT + r"\absent", set()),
    ("Z:\\", set()),
    (UNC_ROOT, set()),
])
def test_path_prefix_filters_keyword_and_semantic_before_ranking(path_service, mode, prefix, expected):
    result = path_service.search("door", mode=mode, filters={"libraryId": "win", "pathPrefix": prefix})
    assert {row["id"] for row in result["results"]} == expected
    assert result["total"] == len(expected)
    if mode == "keyword":
        assert all(row["keywordScore"] is not None for row in result["results"])
    else:
        assert all(row["semanticScore"] == 1 for row in result["results"])


def test_path_prefix_works_without_library_and_combines_other_filters(path_service):
    assert path_service.search(filters={"pathPrefix": "//SERVER/shared sfx/子库/"})["total"] == 1
    path_service.annotate(3, favorite=True)
    result = path_service.search("door", filters={"pathPrefix": ROOT + r"\foo", "favorite": True})
    assert [row["id"] for row in result["results"]] == [3]


@pytest.mark.parametrize("prefix", [None, 5, True, {}, [], "", " ", "relative", "Z:", "\\foo", ROOT + "\0", ROOT + r"\foo\..", pytest.param("Z:\\" + "a" * 32760, id="overlong")])
def test_path_prefix_validation_rejects_invalid_values(prefix):
    with pytest.raises(ValueError):
        validate_filters({"pathPrefix": prefix})


def test_long_unicode_prefix_roundtrips_saved_search_history_and_backup(make_path_service, tmp_path):
    prefix = ROOT + "\\" + "长路径_百分%\\" * 40 + "门\\"
    source = make_path_service(entries=[("win", prefix.rstrip("\\"), 1)])
    options = {"query": "door", "mode": "keyword", "filters": {"libraryId": "win", "pathPrefix": prefix}, "sort": "name"}
    assert source.search("door", mode="keyword", filters=options["filters"], sort="name")["total"] == 1
    source.dispatch("save_search", {"name": "长路径", "options": options})
    summary = source.dispatch("organization", {})
    assert summary["savedSearches"][0]["options"] == options
    assert summary["searchHistory"][0]["options"] == options
    source.history.flush(timeout=3)
    with connect(source.database) as connection:
        assert json.loads(connection.execute("SELECT options_json FROM user_search_history").fetchone()[0]) == options
    backup = source.dispatch("export_personal_backup", {"destination": str(tmp_path / "backups")})
    target = make_path_service("target", entries=[("win", prefix.rstrip("\\"), 1)])
    preview = target.dispatch("preview_personal_restore", {"path": backup["path"], "mode": "replace"})
    assert preview["canRestore"]
    target.dispatch("restore_personal_backup", {"token": preview["token"], "confirmed": True})
    restored = target.dispatch("organization", {})["savedSearches"][0]["options"]
    assert restored == options
    assert target.search("door", mode="keyword", filters=restored["filters"])["total"] == 1


def test_backup_validates_path_prefix_with_recomputed_checksum(path_service, tmp_path):
    path_service.dispatch("save_search", {"name": "folder", "options": {"filters": {"pathPrefix": ROOT}}})
    backup = path_service.dispatch("export_personal_backup", {"destination": str(tmp_path / "backups")})
    destination = Path(backup["path"])
    envelope = json.loads(destination.read_text(encoding="utf-8"))
    options = json.loads(envelope["payload"]["saved_searches"][0]["options_json"])
    options["filters"]["pathPrefix"] = ["not a path"]
    envelope["payload"]["saved_searches"][0]["options_json"] = json.dumps(options)
    envelope["sha256"] = checksum(envelope["payload"])
    destination.write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(ValueError):
        path_service.dispatch("preview_personal_restore", {"path": backup["path"]})


def test_many_indexed_folders_use_bounded_parameters_and_stable_pages(make_path_service):
    entries = [("win", ROOT + f"\\foo\\folder-{number}\\leaf", 1) for number in range(1105)]
    entries.append(("win", ROOT + r"\foobar\not-selected", 1))
    service = make_path_service(entries=entries)
    roots = browse(service)["nodes"]
    assert len(roots) == 1 and roots[0]["count"] == 1106
    nodes = browse(service, parent_path=ROOT)["nodes"]
    assert [(node["name"], node["count"]) for node in nodes] == [("foo", 1105), ("foobar", 1)]
    assert len(browse(service, parent_path=ROOT + r"\foo")["nodes"]) == 1105
    where, params = service._filters({"libraryId": "win", "pathPrefix": ROOT + r"\foo"})
    assert len(params) < 10
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM audio_files a WHERE " + where, params).fetchone()[0] == 1105
    first = service.search("door", mode="semantic", limit=7, filters={"pathPrefix": ROOT + r"\foo"})
    assert first["total"] == 1105
    pages = [service.search(session_id=first["sessionId"], offset=offset, limit=500) for offset in range(0, 1105, 500)]
    assert [row["id"] for page in pages for row in page["results"]] == list(range(1, 1106))


def test_path_navigation_and_new_queries_read_current_index_without_changing_snapshots(path_service):
    filters = {"libraryId": "win", "pathPrefix": ROOT + r"\foo"}
    first = path_service.search("door", mode="keyword", filters=filters)
    with connect(path_service.database) as connection:
        connection.execute("UPDATE audio_files SET parent_path=? WHERE id=3", (ROOT + r"\foobar",))
    nodes = browse(path_service, parent_path=ROOT)["nodes"]
    assert {node["name"].lower(): node["count"] for node in nodes}["foo"] == 2
    assert path_service.search("door", mode="keyword", filters=filters)["total"] == 1
    assert path_service.search(session_id=first["sessionId"])["total"] == 2


@pytest.mark.parametrize("root", [r"\\?\Z:\长路径", r"\\?\UNC\server\share\音效", "Z:\\"])
def test_extended_windows_paths_and_drive_roots_remain_absolute(make_path_service, root):
    folder = root.rstrip("\\") + r"\foo\deep"
    service = make_path_service(root=root, entries=[("win", folder, 1)])
    assert browse(service)["nodes"][0]["path"] == root
    child = browse(service, parent_path=root)["nodes"][0]
    assert child["path"] == root.rstrip("\\") + r"\foo"
    assert child["count"] == 1 and child["hasChildren"]
    assert service.search(filters={"libraryId": "win", "pathPrefix": child["path"].lower() + "\\"})["total"] == 1


def test_literal_sql_characters_and_stored_separators_do_not_broaden_scope(make_path_service):
    folder = ROOT + "\\foo'_%"
    service = make_path_service(entries=[("win", folder.replace("\\", "/") + "/", 1), ("win", ROOT + "\\foo'AB", 1)])
    result = service.search("door", mode="keyword", filters={"pathPrefix": folder + "\\"})
    assert [row["id"] for row in result["results"]] == [1]
    assert browse(service, parent_path=folder)["nodes"] == []

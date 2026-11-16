import argparse
import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from sfx_model_kit.desktop_store import connect, initialize
from verify_packaged_history import JsonlWorker, require


def verify(portable, python_worker=False):
    project = Path(__file__).resolve().parents[1]
    portable = portable.resolve()
    require(any(portable.is_relative_to(project / folder) for folder in ("portable", "portable-candidates")), "Package must stay inside this project")
    directory = project / ".cache" / ("search-tree-verifier-" + str(uuid.uuid4()))
    directory.mkdir()
    data = directory / "data"
    models = directory / "empty-models"
    models.mkdir()
    database = data / "app.sqlite3"
    data.mkdir()
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text(encoding="utf-8"))
    initialize(database)
    with connect(database) as connection:
        connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('tree-qa','Tree QA',?,'2026-09-08','2026-09-08')", (str(directory / "synthetic-audio"),))
        connection.executemany(
            "INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at) VALUES('tree-qa',?,?,?,'wav',?,1,1,'2026-09-08')",
            [(str(directory / "synthetic-audio" / f"tone-{index:04}.wav"), f"tone-{index:04}.wav", f"tone-{index:04}", str(directory / "synthetic-audio")) for index in range(37)],
        )
        before_catalog = [tuple(row) for row in connection.execute("SELECT * FROM audio_files ORDER BY id")]
    executable = project / ".venv/Scripts/python.exe" if python_worker else portable / "resources/worker/sfx-worker.exe"
    command = [str(executable), "-B", "-u", "-m", "sfx_model_kit.desktop_worker"] if python_worker else [str(executable)]
    require(executable.is_file() and executable.resolve().drive.lower() == "e:", "Worker must exist on E drive")
    environment = dict(os.environ, PYTHONPATH=str(project / "src") if python_worker else "", PYTHONHOME="",
                       PYTHONDONTWRITEBYTECODE="1", TEMP=str(directory), TMP=str(directory), SFX_MODEL_ROOT=str(models),
                       SFX_FFMPEG=str(models / "not-present.exe"), OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    report = {"version": 1, "passed": False, "createdAt": datetime.now(timezone.utc).isoformat(), "qaRoot": str(directory),
              "mode": "python-worker" if python_worker else "packaged-worker", "workerPath": str(executable),
              "workerSha256": hashlib.sha256(executable.read_bytes()).hexdigest(), "processes": [], "checks": {}}
    owned = []

    def start(label):
        worker = JsonlWorker(command + ["--data", str(data), "--models", str(models)], directory, environment, label)
        owned.append(worker)
        health = worker.request("health", timeout=60)
        require(Path(health["dataRoot"]).resolve() == data.resolve(), "Worker data ownership mismatch")
        require(Path(health["modelRoot"]).resolve() == models.resolve(), "Worker model ownership mismatch")
        return worker

    try:
        first = start("save")
        original = first.request("search", {"query": "tone", "mode": "keyword", "sort": "random", "limit": 500})
        require(original["total"] == 37, "Fixture search must materialize every synthetic member")
        root_id = str(uuid.uuid4())
        started = time.perf_counter()
        first.request("save_search_node", {"node_id": root_id, "session_id": original["sessionId"]})
        report["saveSeconds"] = time.perf_counter() - started
        updated = first.request("update_search_node", {"node_id": root_id, "title": "重启保留的搜索", "offset": 2,
                                                       "selected_id": original["results"][4]["id"], "scroll_top": 224, "active": True})
        duplicate = first.request("save_search_node", {"node_id": root_id, "session_id": original["sessionId"]})
        require(duplicate == updated, "Retry reset presentation state or created a different node")
        child = first.request("search", {"query": "0036", "mode": "keyword", "within_session": original["sessionId"]})
        child_id = str(uuid.uuid4())
        first.request("save_search_node", {"node_id": child_id, "session_id": child["sessionId"], "parent_id": root_id})
        first.eof()
        first.cleanup()
        second = start("restore")
        tree = second.request("list_search_nodes")
        require(tree["version"] == 1 and len(tree["nodes"]) == 2 and tree["activeId"] == root_id, "Tree or active pointer was not durable")
        saved = next(node for node in tree["nodes"] if node["id"] == root_id)
        require(saved["title"] == "重启保留的搜索" and saved["offset"] == 2 and saved["scrollTop"] == 224, "View state was not durable")
        started = time.perf_counter()
        restored = second.request("search", {"tree_node_id": root_id, "limit": 500})
        report["restoreSeconds"] = time.perf_counter() - started
        require(restored["results"] == original["results"] and restored["total"] == 37, "Restored order, members or scores changed")
        page = second.request("search", {"session_id": restored["sessionId"], "offset": 33, "limit": 3})
        require(page["results"] == original["results"][33:36], "Live paging changed saved ordering")
        restored_child = second.request("search", {"tree_node_id": child_id})
        require(restored_child["results"] == child["results"] and restored_child["scopeTotal"] == 37, "Child snapshot scope changed")
        refined = second.request("search", {"query": "0036", "mode": "keyword", "within_tree_node_id": root_id})
        require(refined["results"] == child["results"] and refined["scopeTotal"] == 37, "Durable parent refinement did not use complete scope")
        deleted = second.request("delete_search_node", {"node_id": root_id})
        require(set(deleted["deletedIds"]) == {root_id, child_id}, "Subtree delete left orphaned descendants")
        require(second.request("list_search_nodes")["nodes"] == [], "Subtree delete was not reflected in listing")
        second.eof()
        second.cleanup()
        third = start("deleted-restart")
        require(third.request("list_search_nodes")["nodes"] == [], "Deleted tree returned after restart")
        third.eof()
        third.cleanup()
        with connect(database) as connection:
            require([tuple(row) for row in connection.execute("SELECT * FROM audio_files ORDER BY id")] == before_catalog, "Tree operations altered catalog assets")
            require(connection.execute("SELECT count(*) FROM search_history").fetchone()[0] == 1, "Restore or refinement unexpectedly added root history")
        report["checks"] = {"completeOrderedRows": True, "duplicateSave": True, "viewState": True, "restart": True,
                            "noModelsAvailable": True, "pageAfterRestore": True, "fullParentRefinement": True,
                            "subtreeDeletionDurable": True, "catalogUnchanged": True, "noExtraRootHistory": True}
        report["passed"] = True
    finally:
        for worker in owned:
            worker.cleanup()
        report["processes"] = [worker.record for worker in owned]
        report["passed"] = report["passed"] and len(owned) == 3 and all(worker.record["readerStopped"] and worker.record["exited"] and worker.record["exitCode"] == 0 for worker in owned)
        report_path = directory / "report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(report_path)
    require(report["passed"], "Owned workers did not shut down cleanly")
    return report


def main():
    parser = argparse.ArgumentParser(description="Hidden owned Worker search-tree restart verification; no desktop or source audio control")
    parser.add_argument("--portable", type=Path, required=True)
    parser.add_argument("--python-worker", action="store_true")
    arguments = parser.parse_args()
    report = verify(arguments.portable, arguments.python_worker)
    print(json.dumps({"passed": report["passed"], "mode": report["mode"], "processes": len(report["processes"]), "checks": report["checks"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

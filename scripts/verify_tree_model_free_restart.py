from pathlib import Path

from verify_packaged_history import JsonlWorker, require


def verify_tree_model_free_restart(portable, data, qa, environment, node_id, expected):
    models = qa / "tree-restart-empty-models"
    models.mkdir()
    isolated = dict(environment, SFX_MODEL_ROOT=str(models), SFX_FFMPEG=str(models / "missing-ffmpeg.exe"))
    worker = JsonlWorker([str(portable / "resources/worker/sfx-worker.exe"), "--data", str(data), "--models", str(models)],
                        qa, isolated, "tree-model-free-restart")
    try:
        health = worker.request("health", timeout=60)
        require(Path(health["modelRoot"]).resolve() == models.resolve() and not list(models.iterdir()), "Restart must have no model or decoder files")
        restored = worker.request("search", {"tree_node_id": node_id, "limit": 500})
        fields = ("id", "score", "keywordScore", "semanticScore")
        require([tuple(row.get(field) for field in fields) for row in restored["results"]]
                == [tuple(row.get(field) for field in fields) for row in expected["results"]], "Actual CLAP scores/order changed after a model-free restart")
        require(restored["total"] == expected["total"] and restored.get("retrieval") == expected.get("retrieval"), "Saved CLAP scope/diagnostics changed")
        page = worker.request("search", {"session_id": restored["sessionId"], "limit": 1})
        require(page["results"] == restored["results"][:1], "Restored semantic live-page path changed its first row")
        worker.eof()
    finally:
        worker.cleanup()
    require(worker.record["exited"] and worker.record["readerStopped"] and worker.record["exitCode"] == 0, "Model-free restart Worker did not exit normally")
    return {"nodeId": node_id, "modelRoot": str(models), "emptyModelDirectory": True, "orderedIdsAndScoresExact": True,
            "diagnosticsExact": True, "total": restored["total"], "livePageExact": True, "process": worker.record}

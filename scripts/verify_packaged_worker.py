import argparse
import json
import os
import sqlite3
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from sfx_model_kit.desktop_store import digest
from verify_reference_input import verify_reference_input
from verify_tree_model_free_restart import verify_tree_model_free_restart
from verify_owner_scheduling import verify_owner_scheduling


def verify_retrieval(request, reference, selected):
    text_params = {"query": "a clear sine wave tone", "mode": "semantic"}
    external_params = {"mode": "audio", "external_reference": reference}
    internal_params = {"mode": "audio", "reference_id": selected["id"]}
    auto = {"version": 1, "mode": "auto"}
    manual = {"version": 1, "mode": "manual", "threshold": 0.2}
    scenarios = [("text-auto", text_params, auto), ("text-manual", text_params, manual),
                 ("text-maximum", text_params, {**manual, "threshold": 1.0}),
                 ("external-auto", external_params, auto), ("external-manual", external_params, manual),
                 ("internal-manual", internal_params, manual)]
    checks = []
    for label, params, policy in scenarios:
        baseline = request("search", params)
        explicit_all = request("search", {**params, "retrieval_policy": {"version": 1, "mode": "all"}})
        assert baseline["results"] == explicit_all["results"], label
        result = request("search", {**params, "retrieval_policy": policy})
        threshold = 0.2 if policy["mode"] == "auto" else policy["threshold"]
        expected = [row for row in baseline["results"] if max(-1, min(1, row["semanticScore"])) >= threshold]
        assert result["results"] == expected and result["total"] == len(expected), label
        diagnostics = result["retrieval"]
        assert diagnostics["requestedMode"] == policy["mode"], diagnostics
        assert diagnostics["candidateCount"] == baseline["total"], diagnostics
        assert diagnostics["acceptedCount"] == len(expected), diagnostics
        assert diagnostics["excludedCount"] == baseline["total"] - len(expected), diagnostics
        page = request("search", {"session_id": result["sessionId"], "limit": 1})
        assert page["retrieval"] == diagnostics and page["total"] == result["total"], label
        if label == "text-maximum":
            assert result["total"] == 0, "Synthetic text fixture must exercise a genuine empty gated result"
            child = request("search", {"within_session": result["sessionId"], **text_params})
            assert child["total"] == 0 and child["scopeTotal"] == 0, child
        checks.append({"label": label, "policy": policy, "diagnostics": diagnostics,
                       "rawRowsExact": True, "pageDiagnosticsFrozen": True})
    saved_options = {}
    for label, options in [
        ("QA policy text", {"query": text_params["query"], "mode": "semantic", "retrievalPolicy": auto}),
        ("QA policy external", {"mode": "audio", "externalReference": reference, "retrievalPolicy": manual}),
        ("QA policy internal", {"mode": "audio", "referenceId": selected["id"], "retrievalPolicy": auto}),
    ]:
        saved = request("save_search", {"name": label, "options": options})
        assert saved["options"]["retrievalPolicy"] == options["retrievalPolicy"], saved
        saved_options[label] = saved["options"]
    history = request("organization")["searchHistory"]
    assert any(item["options"].get("retrievalPolicy") == auto for item in history), history
    assert any(item["options"].get("retrievalPolicy") == manual for item in history), history
    return {"checks": checks, "savedOptions": saved_options, "historyPoliciesPresent": True,
            "syntheticFixtureOnly": True, "humanRelevanceLabels": False}


def main():
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Verify an isolated packaged worker without opening its desktop")
    parser.add_argument("--portable", type=Path, default=project / "portable/SFX Desk Personal")
    portable = parser.parse_args().portable.resolve()
    if not any(portable.is_relative_to(project / folder) for folder in ("portable", "portable-candidates")):
        parser.error("Package must be inside this project's portable or portable-candidates directory")
    qa = project / ".cache" / ("acceptance-" + str(uuid.uuid4()))
    qa.mkdir()
    data = qa / "data"
    data.mkdir()
    source = qa / "audio"
    source.mkdir()
    sf.write(source / "tone.wav", np.sin(np.arange(48000) * 2 * np.pi * 440 / 48000) * .1, 48000)
    (source / "broken.wav").write_bytes(b"invalid audio fixture")
    before = {path.name: digest(path) for path in source.iterdir()}
    with sqlite3.connect(data / "app.sqlite3") as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    environment = dict(os.environ, PYTHONPATH="", PYTHONHOME="", SFX_MODEL_ROOT=str(portable / "resources/models"),
                       SFX_FFMPEG=str(portable / "resources/models/tools/ffmpeg/ffmpeg.exe"),
                       TEMP=str(qa), TMP=str(qa), OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    log = (qa / "worker.log").open("w", encoding="utf-8")
    process = subprocess.Popen([str(portable / "resources/worker/sfx-worker.exe"), "--data", str(data), "--models", str(portable / "resources/models")],
        cwd=qa, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    def request(method, params=None, scheduling=None, expected_error=None):
        request_id = str(uuid.uuid4())
        envelope = {"version": 1, "id": request_id, "method": method, "params": params or {}}
        if scheduling is not None:
            envelope["scheduling"] = scheduling
        process.stdin.write(json.dumps(envelope) + "\n")
        process.stdin.flush()
        response = json.loads(process.stdout.readline())
        assert response["id"] == request_id and response["version"] == 1, response
        if expected_error is not None:
            assert response.get("error", {}).get("code") == expected_error, response
            return response["error"]
        assert "error" not in response, response
        return response["result"]
    try:
        capabilities = request("worker_capabilities")
        assert capabilities == {"multiplexVersion": 2, "schedulingVersion": 1, "schedulingOwnerVersion": 1, "maxInFlight": 64, "maxControlInFlight": 8,
                                "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail", "audition"]}, capabilities
        initial = request("health")
        job = request("start_scan", {"root": str(source)})
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            jobs = request("jobs")
            status = next(item for item in jobs if item["id"] == job["jobId"])
            if status["state"] in ("completed", "failed"):
                break
            time.sleep(.5)
        assert status["state"] == "completed", status
        assert status["completed"] == 1 and status["failed"] == 1, status
        health = request("health")
        assert health["files"] == 2 and health["vectors"] == 1, health
        result = request("search", {"query": "a clear sine wave tone", "mode": "semantic"})
        assert not result["warning"] and result["results"][0]["fileName"] == "tone.wav", result
        repeated = request("search", {"query": "a clear sine wave tone", "mode": "semantic"})
        assert repeated["results"] == result["results"] and repeated["sessionId"] != result["sessionId"], repeated
        semantic_tree_id = str(uuid.uuid4())
        semantic_tree = request("save_search_node", {"node_id": semantic_tree_id, "session_id": result["sessionId"]})
        assert semantic_tree["id"] == semantic_tree_id and semantic_tree["total"] == result["total"], semantic_tree
        cancelled_token = {"scope": "search", "generation": 1}
        cancel_before = request("cancel_request", cancelled_token)
        assert cancel_before["status"] == "not_found", cancel_before
        cancelled_search = request("search", {"query": "cancelled-acceptance-probe", "mode": "keyword"},
                                   scheduling=cancelled_token, expected_error="RequestCancelled")
        with sqlite3.connect((data / "app.sqlite3").as_uri() + "?mode=ro", uri=True) as connection:
            assert connection.execute("SELECT count(*) FROM search_history WHERE query='cancelled-acceptance-probe'").fetchone()[0] == 0
        scheduled = request("search", {"query": "tone", "mode": "keyword"}, scheduling={"scope": "search", "generation": 2})
        assert scheduled["results"][0]["id"] == result["results"][0]["id"]
        committed_cancel = request("cancel_request", {"scope": "search", "generation": 2})
        assert committed_cancel["status"] == "committed", committed_cancel
        cancelled_preview = request("cancel_request", {"scope": "preview", "generation": 1})
        assert cancelled_preview["status"] == "not_found", cancelled_preview
        request("preview", {"file_id": result["results"][0]["id"]}, scheduling={"scope": "preview", "generation": 1}, expected_error="RequestCancelled")
        cancellation_receipts = {"beforeAdmission": cancel_before, "cancelledSearch": cancelled_search,
                                 "historyAbsent": True, "afterCommit": committed_cancel, "previewBeforeAdmission": cancelled_preview}
        with sqlite3.connect((data / "app.sqlite3").as_uri() + "?mode=ro", uri=True) as connection:
            schema_version = connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
            mapping_revisions = connection.execute("SELECT count(*) FROM vector_mapping_revisions WHERE revision>0").fetchone()[0]
        assert schema_version == 8 and mapping_revisions == 1
        selected = result["results"][0]
        burst = {}
        burst_started = time.monotonic()
        for method, params in [("preview", {"file_id": selected["id"]}),
                               ("search", {"query": "tone", "mode": "keyword"}),
                               ("health", {}), ("search", {"session_id": result["sessionId"]})]:
            request_id = str(uuid.uuid4())
            burst[request_id] = {"method": method, "params": params}
            process.stdin.write(json.dumps({"version": 1, "id": request_id, "method": method, "params": params}) + "\n")
        process.stdin.flush()
        burst_responses = []
        for response_index in range(len(burst)):
            response = json.loads(process.stdout.readline())
            assert response["version"] == 1 and "error" not in response, response
            sent = burst.pop(response["id"])
            if sent["method"] == "search":
                assert [row["id"] for row in response["result"]["results"]] == [selected["id"]], response
            elif sent["method"] == "preview":
                assert Path(response["result"]["path"]).is_file(), response
            elif sent["method"] == "health":
                assert response["result"]["files"] == 2 and response["result"]["vectors"] == 1, response
            burst_responses.append({"id": response["id"], "method": sent["method"],
                                    "elapsedMs": round((time.monotonic() - burst_started) * 1000, 3)})
        assert not burst
        paths = request("browse_paths", {"library_id": selected["libraryId"]})
        assert paths["nodes"][0]["path"] == str(source) and paths["nodes"][0]["count"] == 2, paths
        scoped = request("search", {"query": "tone", "mode": "keyword", "filters": {"libraryId": selected["libraryId"], "pathPrefix": str(source)}})
        assert [row["id"] for row in scoped["results"]] == [selected["id"]], scoped
        outside = request("search", {"query": "tone", "mode": "keyword", "filters": {"libraryId": selected["libraryId"], "pathPrefix": str(source) + "-sibling"}})
        assert outside["total"] == 0, outside
        semantic_page = request("search", {"session_id": result["sessionId"], "limit": 1})
        assert semantic_page["results"] == result["results"] and semantic_page["totalIsExact"]
        refined = request("search", {"within_session": result["sessionId"], "query": "tone", "mode": "keyword", "sort": "name"})
        assert refined["withinResults"] and refined["scopeTotal"] == 1 and refined["results"][0]["id"] == selected["id"]
        translation = request("translate_zh_en", {"text": "一个沉重的金属门猛地关上"})
        assert "door" in translation["translated"].lower(), translation
        translation_reference_controls = {}
        for literal, expected in (("铠甲", "Armor"), ("狗在远处吠叫", "Dogs barking far away"), ("蛛丝发射", "The spiders are firing")):
            checked = request("translate_zh_en", {"text": literal})
            assert checked["translated"] == expected, checked
            translation_reference_controls[literal] = checked
        chinese_search = request("search", {"query": "雨水滴在金属屋顶上", "mode": "hybrid"})
        assert chinese_search["translatedQuery"] and not chinese_search["warning"], chinese_search
        request("annotate", {"file_id": selected["id"], "favorite": True, "tags": ["QA"]})
        folder = request("save_collection", {"name": "打包验收文件夹", "kind": "folder"})
        playlist = request("save_collection", {"name": "候选素材", "kind": "playlist", "parent_id": folder["id"], "description": "只保存个人引用"})
        playlist = request("edit_playlist", {"collection_id": playlist["id"], "expected_revision": playlist["revision"], "add_ids": [selected["id"]]})
        request("batch_annotate", {"file_ids": [selected["id"]], "add_tags": ["打包验收"], "note": "收藏备注持久化"})
        options = {"query": "tone", "mode": "keyword", "filters": {"tag": "打包验收", "playlistId": playlist["id"]}, "sort": "relevance", "personalizationMode": "boost"}
        request("save_search", {"name": "命名搜索", "options": options})
        request("favorite_library", {"library_id": selected["libraryId"], "favorite": True})
        request("record_interaction", {"file_ids": [selected["id"]], "action": "play"})
        neutral = request("search", {"query": "tone", "mode": "keyword"})
        boosted = request("search", {"query": "tone", "mode": "keyword", "personalization_mode": "boost"})
        assert boosted["personalizationPolicy"] == "usage-prior-v1"
        assert boosted["results"][0]["score"] > neutral["results"][0]["score"]
        assert boosted["results"][0]["keywordScore"] == neutral["results"][0]["keywordScore"]
        assert request("search", {"session_id": boosted["sessionId"]})["results"] == boosted["results"]
        organization = request("organization")
        assert organization["savedSearches"][0]["options"] == options, organization
        assert organization["favoriteLibraries"] == [selected["libraryId"]], organization
        assert request("detail", {"file_id": selected["id"]})["favoriteNote"] == "收藏备注持久化"
        assert request("playlist_items", {"collection_id": playlist["id"]})["items"][0]["id"] == selected["id"]
        assert request("search", {"query": "tone", "mode": "keyword", "filters": options["filters"]})["results"][0]["id"] == selected["id"]
        preview = request("preview", {"file_id": selected["id"]}, scheduling={"scope": "preview", "generation": 2})
        assert preview["duration"] == 1 and len(preview["peaks"]) == 600
        assert preview["channels"] == 1 and preview["sampleRate"] == 48000
        assert preview["channelPeaks"] == [preview["peaks"]]
        reference_job = request("start_external_reference", {"path": str(source / "tone.wav")})
        during_reference = request("search", {"query": "tone", "mode": "keyword"})
        assert during_reference["results"][0]["id"] == selected["id"]
        reference_deadline = time.monotonic() + 180
        while time.monotonic() < reference_deadline:
            reference_job = request("external_reference_status", {"job_id": reference_job["id"]})
            if reference_job["state"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(.1)
        assert reference_job["state"] == "completed", reference_job
        reference = reference_job["reference"]
        assert reference["preprocessing"] == "clap-lora-v3-mean-10s-hop5-ffmpeg-v1"
        external_search = request("search", {"mode": "audio", "external_reference": reference})
        assert external_search["results"][0]["id"] == selected["id"] and external_search["results"][0]["semanticScore"] > .99999, external_search
        assert request("search", {"session_id": external_search["sessionId"]})["results"] == external_search["results"]
        request("save_search", {"name": "外部参考快照", "options": {"mode": "audio", "externalReference": reference}})
        retrieval_verification = verify_retrieval(request, reference, selected)
        saved = request("save_project", {"project": {"name": "Packaged studio QA", "tail": .2,
            "layers": [{"fileId": selected["id"], "trimEnd": .5, "offset": .1, "effects": [{"type": "lowpass", "frequency": 3000}]}]}})
        render = request("render_project", {"project_id": saved["id"], "expected_revision": saved["revision"], "stems": True})
        render_deadline = time.monotonic() + 60
        while time.monotonic() < render_deadline:
            rendered = next(item for item in request("render_history") if item["id"] == render["jobId"])
            if rendered["state"] not in ("running", "cancelling"):
                break
            time.sleep(.2)
        assert rendered["state"] == "completed", rendered
        assert len(rendered["result"]["outputs"]) == 2, rendered
        assert abs(rendered["result"]["duration"] - .8) < .01, rendered
        backup = request("export_personal_backup", {"destination": str(qa / "backups")})
        restore_preview = request("preview_personal_restore", {"path": backup["path"]})
        assert restore_preview["canRestore"] and not any(restore_preview["conflicts"].values()), restore_preview
        restored = request("restore_personal_backup", {"token": restore_preview["token"], "confirmed": True})
        assert Path(restored["recoveryPath"]).is_file(), restored
        restored_searches = {item["name"]: item["options"] for item in request("organization")["savedSearches"]}
        assert restored_searches["命名搜索"] == options
        assert "retrievalPolicy" not in restored_searches["外部参考快照"]
        assert restored_searches["外部参考快照"]["externalReference"] == reference
        assert all(restored_searches[name] == expected for name, expected in retrieval_verification["savedOptions"].items())
        retrieval_verification["backupRoundTripExact"] = True
        assert request("load_project", {"project_id": saved["id"]})["revision"] > saved["revision"]
        clip = request("prepare_clip", {"file_id": selected["id"], "source_identity": preview["sourceIdentity"], "start": .25, "end": .75})
        original_samples, original_rate = sf.read(source / "tone.wav", always_2d=True)
        clipped_samples, clipped_rate = sf.read(clip["path"], always_2d=True)
        assert original_rate == clipped_rate and np.array_equal(clipped_samples, original_samples[12000:36000]), clip
        reference_input = verify_reference_input(request, qa)
        owner_scheduling = verify_owner_scheduling(request, process)
        process.stdin.close()
        worker_exit_code = process.wait(timeout=10)
        assert worker_exit_code == 0, f"Packaged worker did not shut down cleanly: {worker_exit_code}"
        assert Path(clip["path"]).is_file(), "Prepared clip disappeared after worker shutdown"
        assert Path(reference_input["preview"]["path"]).is_file(), "Reference audition disappeared after worker shutdown"
        tree_restart = verify_tree_model_free_restart(portable, data, qa, environment, semantic_tree_id, result)
        assert Path(clip["path"]).is_file() and Path(reference_input["preview"]["path"]).is_file(), "A restart removed an already delivered clip or reference audition"
        report = {"qaRoot": str(qa), "portablePath": str(portable), "appSha256": digest(portable / "SFX Desk Personal.exe"), "workerSha256": digest(portable / "resources/worker/sfx-worker.exe"), "initial": initial, "health": health, "job": status,
                  "capabilities": capabilities, "multiplexBurst": burst_responses, "cancellationReceipts": cancellation_receipts, "ownerScheduling": owner_scheduling, "workerExitCode": worker_exit_code,
                  "search": result, "repeatedSearch": repeated, "schemaVersion": schema_version, "mappingRevisions": mapping_revisions, "semanticPage": semantic_page, "refinedSearch": refined, "translation": translation, "chineseSearch": chinese_search, "neutralKeywordSearch": neutral, "personalizedKeywordSearch": boosted, "render": rendered, "organization": organization, "backup": backup, "restore": restored,
                  "indexedPaths": paths, "pathScopedSearch": scoped, "outsideScopeCount": outside["total"], "externalReferenceJob": reference_job, "externalSearch": external_search, "keywordDuringReference": during_reference, "clip": clip, "clipSamplesExact": True, "desktopControlled": False, "nativeClipboardTested": False, "dawDropTested": False,
                  "retrievalVerification": retrieval_verification,
                  "translationReferenceControls": translation_reference_controls,
                  "referenceInputVerification": reference_input,
                  "semanticTreeRestartVerification": tree_restart,
                  "previewDuration": preview["duration"], "sourceUnchanged": before == {path.name: digest(path) for path in source.iterdir()}}
        assert report["sourceUnchanged"], report
        report_path = project / "reports" / f"packaged-worker-{datetime.now():%Y-%m-%d-%H%M%S}.json"
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(str(report_path), flush=True)
        print(json.dumps(report), flush=True)
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        log.close()


if __name__ == "__main__":
    main()

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
import time

from sfx_model_kit.desktop_store import digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--portable", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output")
    parser.add_argument("--preview-reference")
    parser.add_argument("--wait-warmup", action="store_true")
    parser.add_argument("--phase-preview", action="store_true")
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    portable = Path(arguments.portable).resolve()
    profile = Path(arguments.profile).resolve()
    output = Path(arguments.output).resolve() if arguments.output else profile
    if not output.is_relative_to(root / ".cache"):
        raise ValueError("Verification output must stay in the project cache")
    if arguments.output:
        output.mkdir(parents=True, exist_ok=False)
    if not portable.is_relative_to(root / "portable-candidates") or not profile.is_relative_to(root / ".cache"):
        raise ValueError("Only owned candidate packages and isolated QA profiles are allowed")
    worker = portable / "resources/worker/sfx-worker.exe"
    models = portable / "resources/models"
    environment = dict(os.environ, PYTHONPATH="", PYTHONHOME="", SFX_MODEL_ROOT=str(models),
                       TEMP=str(profile), TMP=str(profile), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    with (output / "packaged-worker.log").open("w", encoding="utf8") as log:
        process = subprocess.Popen([str(worker), "--data", str(profile), "--models", str(models)],
            cwd=profile, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            text=True, encoding="utf8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        timer = threading.Timer(300, process.kill)
        timer.start()
        request_id = 0

        def request(method, params=None):
            nonlocal request_id
            request_id += 1
            identifier = str(request_id)
            process.stdin.write(json.dumps({"version": 1, "id": identifier, "method": method, "params": params or {}}) + "\n")
            process.stdin.flush()
            response = json.loads(process.stdout.readline())
            assert response["id"] == identifier and "error" not in response, response
            return response["result"]

        report = {"portable": str(portable), "appSha256": digest(portable / "SFX Desk Personal.exe"),
                  "workerSha256": digest(worker), "queries": [], "actualUserProfileModified": False}
        try:
            report["health"] = request("health")
            assert report["health"]["dataRoot"] == str(profile)
            assert report["health"]["modelRoot"] == str(models)
            if arguments.wait_warmup:
                started = time.perf_counter()
                status = report["health"]["searchWarmup"]
                while status["state"] not in ("ready", "partial", "cancelled"):
                    if time.perf_counter() - started > 120:
                        raise TimeoutError("Packaged search warmup did not finish")
                    time.sleep(.2)
                    status = request("health")["searchWarmup"]
                assert status["state"] == "ready", status
                report["warmup"] = {"secondsAfterHealth": time.perf_counter() - started, "status": status}
                print(json.dumps(report["warmup"]), flush=True)
            prepared = request("translate_zh_en", {"text": "弓箭"})
            assert prepared == {"original": "弓箭", "translated": "bow and arrow shoot", "model": "native-sfx-terms-v1"}
            report["bowPreparation"] = prepared
            for query, prefixes in [
                ("弓箭", ["Bow Arrow Impact 09", "Bow Arrow Impact 10", "Bow Arrow Impact 08"]),
                ("armor", ["WEAPArmr_Full Plate Step Walk", "WEAPBow_Crossbow Large Handling 01", "EQUIPTact_Soldier World W-1"]),
                ("The spiders fire.", ["FIRESizz_Fuse Burn Very Short Mic 01", "CECK FIRE Gas Lighter", "NP03 0530 Country fire burn"]),
                ("FPS游戏中主角修甲时铁板与衣服接触摩擦声", ["WEAPArmr_Armor Plate Iron Bodyfall 03", "WEAPArmr_Armor Plate Iron Bodyfall 01", "WEAPArmr_Armor Plate Iron Bodyfall Chain 02"]),
                ("蛛丝发射", ["SCIWeap_SHOT Medium Laser Proton Popper Auto", "SCIWeap_SHOT Medium Gun Sharp Shooter Auto", "HF-DS Volley Large Group Close"]),
            ]:
                started = time.perf_counter()
                result = request("search", {"query": query, "mode": "hybrid", "limit": 50})
                assert result["warning"] is None, result["warning"]
                assert result["retrieval"]["rankingAlgorithm"] == "native-bm25-clap-v1"
                if prefixes:
                    assert all(result["results"][position]["fileName"].startswith(prefix) for position, prefix in enumerate(prefixes))
                if query == "蛛丝发射":
                    assert result["translatedQuery"] == "The spiders are firing"
                    names = ["SCIWeap_SHOT Medium Laser Proton Popper Auto", "SCIWeap_SHOT Medium Gun Sharp Shooter Auto",
                             "HF-DS Volley Large Group Close", "Siege Trebuchet Fire Shot", "HF-DS Volley Small Group Close",
                             "HF-DS Volley Medium Group Close", "HF-DS Volley Large Group Distant", "HF-DS Volley Medium Group Distant",
                             "GUNTech_Sci Fi Plasma Burst Load Up 01", "AWDS MG MG42 Distant Auto"]
                    assert all(result["results"][position]["fileName"].startswith(name) for position, name in enumerate(names))
                    assert [f"{row['score']:.2f}" for row in result["results"][:10]] == ["0.55", "0.40", "0.38", "0.37", "0.37", "0.37", "0.37", "0.36", "0.36", "0.35"]
                if query == "弓箭":
                    names = ["Bow Arrow Impact 09", "Bow Arrow Impact 10", "Bow Arrow Impact 08",
                             "Bow Arrow Impact 06", "Bow Arrow Impact 03", "Bow Arrow Impact 05", "Bow Arrow Impact 04",
                             "WEAPArro_Grab Quiver Soft Few Arrows Single 01", "Bow Shot 09", "Bow Arrow Impact 07",
                             "Bow Shot 14", "Bow Arrow Impact 02", "SPRTMisc_Archery Arrow Strikes Cabbage 01",
                             "Bow Arrow Impact Metal", "Bow Shot 12", "Bow Arrow FlyBy Air 07"]
                    assert result["translatedQuery"] == "bow and arrow shoot"
                    assert result["total"] == 141638
                    assert result["retrieval"]["requestedMode"] == "all"
                    assert all(result["results"][position]["fileName"].startswith(name) for position, name in enumerate(names))
                    assert [f"{row['score']:.2f}" for row in result["results"][:16]] == [
                        "0.63", "0.63", "0.60", "0.60", "0.60", "0.59", "0.58", "0.56",
                        "0.56", "0.55", "0.55", "0.55", "0.55", "0.55", "0.54", "0.54"]
                    report["bowScreenshotTop16"] = True
                if query.startswith("FPS游戏中"):
                    names = ["WEAPArmr_Armor Plate Iron Bodyfall 03", "WEAPArmr_Armor Plate Iron Bodyfall 01",
                             "WEAPArmr_Armor Plate Iron Bodyfall Chain 02", "WEAPArmr_Armor Plate Iron Bodyfall Chain 03",
                             "WEAPArmr_Armor Plate Iron Bodyfall 02", "WEAPArmr_Armor Plate Iron Bodyfall Chain 01",
                             "WEAPArmr_Armor Plate Iron Impact Soft Chain 01", "WEAPArmr_Armor Plate Iron Impact Soft 02",
                             "WEAPArmr_Plate Armor Steel Handling 01", "WEAPArmr_Plate Armor Steel Handling 03",
                             "WEAPArmr_Plate Armor Steel Handling 02", "WEAPArmr_Full Plate Drag", "WEAPArmr_Plate Armor Steel Handling Short 02"]
                    assert all(result["results"][position]["fileName"].startswith(name) for position, name in enumerate(names))
                    assert [f"{row['score']:.2f}" for row in result["results"][:13]] == ["0.64", "0.62", "0.61", "0.60", "0.60", "0.59", "0.56", "0.53", "0.50", "0.48", "0.47", "0.46", "0.45"]
                entry = {"query": query, "seconds": time.perf_counter() - started, "translatedQuery": result.get("translatedQuery"),
                         "total": result["total"], "nativeFirstThreeVerified": bool(prefixes), "top": result["results"]}
                report["queries"].append(entry)
                print(json.dumps({**entry, "top": [{"fileName": row["fileName"], "score": row["score"]} for row in entry["top"][:3]]}, ensure_ascii=False), flush=True)
            report["warmQueries"] = []
            for previous in report["queries"]:
                started = time.perf_counter()
                result = request("search", {"query": previous["query"], "mode": "hybrid", "limit": 200})
                elapsed = time.perf_counter() - started
                assert result["results"][:50] == previous["top"]
                assert result["total"] == previous["total"]
                entry = {"query": previous["query"], "seconds": elapsed, "exactTop50": True, "total": result["total"]}
                report["warmQueries"].append(entry)
                print(json.dumps(entry, ensure_ascii=False), flush=True)
            if arguments.preview_reference:
                import soundfile as sf

                reference = Path(arguments.preview_reference).resolve()
                if not reference.is_relative_to(root / ".cache"):
                    raise ValueError("Preview evidence must be an owned QA artifact")
                report["previews"] = []
                for record in json.loads(reference.read_text(encoding="utf8")):
                    if "source_metadata" not in record:
                        continue
                    source = Path(record["path"])
                    before = source.stat()
                    started = time.perf_counter()
                    waveform = request("preview", {"file_id": record["id"], **({"phase": "waveform"} if arguments.phase_preview else {})})
                    waveform_elapsed = time.perf_counter() - started
                    assert {key: waveform[key] for key in record["source_metadata"]} == record["source_metadata"]
                    result = waveform if waveform["path"] else request("preview", {"file_id": record["id"], "source_identity": waveform["sourceIdentity"]})
                    elapsed = time.perf_counter() - started
                    assert {key: result[key] for key in record["source_metadata"]} == record["source_metadata"]
                    pcm, rate = sf.read(result["path"], dtype="int16", always_2d=True)
                    assert hashlib.sha256(pcm.tobytes()).hexdigest() == record["playback_pcm_sha256"]
                    assert rate == record["playback_rate"] and len(pcm) == record["playback_frames"]
                    repeats = []
                    for repetition in range(3):
                        started = time.perf_counter()
                        assert request("preview", {"file_id": record["id"], **({"phase": "waveform"} if arguments.phase_preview else {})}) == result
                        repeats.append(time.perf_counter() - started)
                    after = source.stat()
                    assert (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns)
                    assert digest(source) == record["source_sha256"]
                    entry = {"id": record["id"], "seconds": elapsed, "waveformSeconds": waveform_elapsed,
                             "earlyWaveform": not bool(waveform["path"]), "repeatSeconds": repeats,
                             "exactPeaksAndPcm": True, "sourceUnchanged": True, "channels": result["channels"]}
                    report["previews"].append(entry)
                    print(json.dumps(entry), flush=True)
                assert not list((profile / "cache/previews").glob("*.partial*"))
            process.stdin.close()
            assert process.wait(timeout=30) == 0
            report["cleanExit"] = True
            (output / "packaged-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)


if __name__ == "__main__":
    main()

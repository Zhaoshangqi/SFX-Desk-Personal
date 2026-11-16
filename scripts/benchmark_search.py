import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
QA_DATA = PROJECT / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data"
QUERIES = [
    ("metal door", "a heavy metal door slams shut", "沉重的金属门猛地关上"),
    ("wind", "wind blowing through trees", "风吹过树林"),
    ("water", "water splashing into a pool", "水溅入水池"),
    ("glass", "glass shattering on a hard floor", "玻璃落在硬地面上碎裂"),
    ("wood", "a wooden plank snapping in half", "木板折断成两半"),
    ("footstep", "slow footsteps on gravel", "人在碎石路上缓慢行走"),
    ("engine", "a truck engine idling nearby", "附近的卡车发动机怠速运转"),
    ("rain", "rain falling onto a metal roof", "雨水落在金属屋顶上"),
    ("fire", "a small fire crackling softly", "小火堆轻轻噼啪作响"),
    ("explosion", "a distant muffled explosion", "远处沉闷的爆炸声"),
    ("sword", "a sword scraping against metal", "刀剑刮擦金属"),
    ("cloth", "a jacket rustling with movement", "外套随着动作摩擦作响"),
    ("bird", "birds chirping in a quiet forest", "鸟儿在安静的森林中鸣叫"),
    ("dog", "a dog barking from a distance", "狗在远处吠叫"),
    ("machine", "a mechanical switch clicking twice", "机械开关咔嗒响了两次"),
    ("electric", "a short electrical spark buzzing", "短促的电火花嗡嗡作响"),
    ("stone", "a heavy stone sliding across concrete", "沉重石块在混凝土地面滑动"),
    ("whoosh", "a fast airy whoosh passing by", "快速的空气呼啸声掠过"),
    ("bell", "a small bell ringing then fading", "小铃铛响起后逐渐消失"),
    ("impact", "a deep punchy impact with a short tail", "低沉有力的撞击声带短尾音"),
]


def run_mode(mode):
    from sfx_model_kit.desktop_service import DesktopService

    database = QA_DATA / "app.sqlite3"
    if QA_DATA.resolve() != QA_DATA or not database.is_file():
        raise ValueError("The exact isolated QA database is required")
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        counts = dict(connection.execute("SELECT 'files',count(*) FROM audio_files WHERE available=1 UNION ALL SELECT 'vectors',count(DISTINCT v.file_id) FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1"))
        matrices = [Path(row[0]).resolve() for row in connection.execute("SELECT matrix_path FROM vector_generations WHERE state='active'")]
    owned_vectors = (PROJECT / "portable/SFX Desk Personal/data").resolve()
    if any(not path.is_relative_to(owned_vectors) and not path.is_relative_to(QA_DATA) for path in matrices):
        raise ValueError("Only personal or isolated QA vector generations are allowed")
    before = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}
    started = time.perf_counter()
    service = DesktopService(QA_DATA, PROJECT / "portable/SFX Desk Personal/resources/models")
    setup_ms = (time.perf_counter() - started) * 1000
    query_index = {"keyword": 0, "semantic": 1, "chinese": 2}[mode]
    engine_mode = "hybrid" if mode == "chinese" else mode
    samples = []

    def measure(kind, **params):
        started = time.perf_counter()
        result = service.search(**params)
        elapsed_ms = (time.perf_counter() - started) * 1000
        snapshot = service.search_sessions.get(result["sessionId"])
        samples.append({"kind": kind, "params": params, "wallMs": round(elapsed_ms, 3), "serviceMs": result["elapsedMs"], "total": result["total"],
                        "warning": result["warning"], "translatedQuery": result.get("translatedQuery"),
                        "orderedRowsSha256": hashlib.sha256(snapshot.rows.tobytes()).hexdigest(),
                        "top50": [{key: item.get(key) for key in ("id", "fileName", "score", "semanticScore", "keywordScore")} for item in result["results"][:50]]})
        return result

    try:
        cold_query = ("ambience field", "a field recording of distant ambience", "一段远处的环境声录音")[query_index]
        measure("process-cold", query=cold_query, mode=engine_mode)
        for terms in QUERIES:
            measure("warm-query", query=terms[query_index], mode=engine_mode)
        for attempt in range(20):
            last = measure("repeat-query", query=QUERIES[attempt % 5][query_index], mode=engine_mode)
        for attempt in range(20):
            measure("snapshot-page", session_id=last["sessionId"], offset=200 if last["total"] > 200 else 0)
        summary = {}
        for kind in ("process-cold", "warm-query", "repeat-query", "snapshot-page"):
            durations = [sample["wallMs"] for sample in samples if sample["kind"] == kind]
            summary[kind] = {"samples": len(durations), "medianMs": round(float(np.median(durations)), 3), "p95Ms": round(float(np.percentile(durations, 95)), 3), "maxMs": max(durations)}
    finally:
        service.matrices.clear()
        service.close()
    if before != {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in matrices}:
        raise ValueError("Vector artifact changed during measurement")
    return {"mode": mode, "counts": counts, "setupMs": round(setup_ms, 3), "vectorStatsUnchanged": True, "summary": summary, "samples": samples}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", choices=("keyword", "semantic", "chinese"))
    parser.add_argument("--label", default="r2-baseline")
    parser.add_argument("--compare", type=Path)
    arguments = parser.parse_args()
    if arguments.child:
        print(json.dumps(run_mode(arguments.child)), flush=True)
        return
    source_paths = [PROJECT / "src/sfx_model_kit" / name for name in ("desktop_service.py", "runtime.py", "vector_search.py", "desktop_schema.sql", "search_sessions.py")]
    source_hashes = {str(path.relative_to(PROJECT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths}
    report = {"label": arguments.label, "qaData": str(QA_DATA), "method": "New process per mode; process-cold does not flush OS caches. Twenty distinct new queries after model warmup, twenty repeated queries, twenty pages. Wall time includes persisted search history. No cProfile, GUI, native drag, audio-source reads or original SoundSeeker index access. Performance is for the Python service, not desktop request queues.",
              "python": sys.version, "threadEnvironment": {name: os.environ.get(name) for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
              "sourceHashes": source_hashes, "runs": []}
    for mode in ("keyword", "semantic", "chinese"):
        completed = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--child", mode], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=600)
        result = json.loads(completed.stdout)
        report["runs"].append(result)
        print(json.dumps({"mode": mode, "summary": result["summary"]}), flush=True)
    report["sourcesUnchanged"] = source_hashes == {str(path.relative_to(PROJECT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths}
    if arguments.compare:
        baseline = json.loads(arguments.compare.read_text(encoding="utf-8-sig"))
        mismatches = []
        comparisons = 0
        for before, after in zip(baseline["runs"], report["runs"], strict=True):
            if before["mode"] != after["mode"] or before["counts"] != after["counts"]:
                raise ValueError("Benchmark modes or catalog counts differ")
            for index, (old, new) in enumerate(zip(before["samples"], after["samples"], strict=True)):
                comparisons += 1
                keys = ("kind", "total", "warning", "translatedQuery", "orderedRowsSha256", "top50")
                differences = [key for key in keys if old.get(key) != new.get(key)]
                if {key: value for key, value in old["params"].items() if key != "session_id"} != {key: value for key, value in new["params"].items() if key != "session_id"}:
                    differences.append("params")
                if differences:
                    mismatches.append({"mode": before["mode"], "index": index, "query": new["params"].get("query"), "fields": differences})
        report["comparison"] = {"baseline": str(arguments.compare.resolve()), "samples": comparisons, "mismatches": mismatches}
    destination = PROJECT / "reports" / f"search-benchmark-{datetime.now():%Y-%m-%d-%H%M%S}.json"
    destination.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(str(destination), flush=True)
    if not report["sourcesUnchanged"] or report.get("comparison", {}).get("mismatches"):
        raise ValueError("Source changed during benchmarking or search outputs differ; inspect the report")


if __name__ == "__main__":
    main()

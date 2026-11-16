import argparse
import json
import hashlib
import sqlite3
import statistics
import threading
import time
import uuid
from pathlib import Path

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, now
from sfx_model_kit.organization import search_options


PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / ".cache/search-catalog-22a39e643fe8490982f002834d24776d/data/app.sqlite3"
QUERIES = ["metal door", "wind", "water", "footsteps", "impact", "explosion", "car", "engine",
           "wood", "glass", "birds", "rain", "fire", "magic", "robot", "whoosh", "sword", "gun", "click", "ambience"]


def summarize(samples):
    ordered = sorted(samples)
    return {"count": len(samples), "medianMs": statistics.median(samples), "p95Ms": ordered[18], "samplesMs": samples}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--synchronous-control", action="store_true")
    arguments = parser.parse_args()
    data = PROJECT / ".cache" / ("history-latency-" + uuid.uuid4().hex)
    data.mkdir()
    database = data / "app.sqlite3"
    with sqlite3.connect(SOURCE.as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(database) as destination:
            source.backup(destination)
    service = DesktopService(data, PROJECT / "models")
    original = service.organization.record_search

    def synchronous_control(options):
        normalized = search_options(options)
        serialized = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
        signature = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        used_at = now()
        with connect(database) as connection:
            if normalized["query"]:
                connection.execute("INSERT OR REPLACE INTO search_history(query,mode,used_at) VALUES(?,?,?)",
                                   (normalized["query"], normalized["mode"], used_at))
            connection.execute("INSERT OR REPLACE INTO user_search_history(signature,options_json,used_at) VALUES(?,?,?)",
                               (signature, serialized, used_at))
            connection.execute("DELETE FROM user_search_history WHERE signature NOT IN (SELECT signature FROM user_search_history ORDER BY used_at DESC LIMIT 200)")

    if arguments.synchronous_control:
        original = synchronous_control
    phases = []
    try:
        with sqlite3.connect(database) as connection:
            files = connection.execute("SELECT count(*) FROM audio_files WHERE available=1").fetchone()[0]
        for held_writer in (False, True):
            totals = []
            history_samples = []
            counts = []
            fingerprints = []
            writer_active_at_return = []
            for query in QUERIES:
                ready = threading.Event()
                completed = threading.Event()
                writers = []

                def hold_writer():
                    with sqlite3.connect(database) as connection:
                        connection.execute("BEGIN IMMEDIATE")
                        ready.set()
                        time.sleep(0.3)
                        connection.rollback()
                    completed.set()

                def record(options):
                    writer = threading.Thread(target=hold_writer) if held_writer else None
                    if writer:
                        writers.append(writer)
                        writer.start()
                        if not ready.wait(5):
                            raise RuntimeError("Writer fixture did not acquire the transaction")
                    started = time.perf_counter()
                    try:
                        return original(options)
                    finally:
                        history_samples.append((time.perf_counter() - started) * 1000)

                service.organization.record_search = record
                started = time.perf_counter()
                try:
                    result = service.search(query, mode="keyword", limit=50)
                    totals.append((time.perf_counter() - started) * 1000)
                    counts.append(result["total"])
                    writer_active_at_return.append(held_writer and not completed.is_set())
                    top = [[item[key] for key in ("id", "score", "keywordScore", "semanticScore")] for item in result["results"]]
                    fingerprints.append({"top50Sha256": hashlib.sha256(json.dumps(top).encode()).hexdigest(),
                                         "snapshotSha256": hashlib.sha256(service.search_sessions.get(result["sessionId"]).rows.tobytes()).hexdigest()})
                finally:
                    for writer in writers:
                        writer.join()
                if hasattr(service, "history"):
                    service.history.flush(timeout=5)
                    status = service.history.status()
                    if status["pending"] or status["failed"]:
                        raise RuntimeError("History did not settle after the measurement")
            phases.append({"heldWriterAtHistoryEntry": held_writer, "writerHoldMs": 300 if held_writer else 0,
                           "totalSearch": summarize(totals), "historyWrite": summarize(history_samples), "resultCounts": counts,
                           "fingerprints": fingerprints, "writerStillActiveAtSearchReturn": writer_active_at_return})
        print(json.dumps({"database": str(database), "availableFiles": files, "queries": QUERIES, "phases": phases,
                          "historyMode": "matched-synchronous-control" if arguments.synchronous_control else "durable-outbox",
                          "desktopControlled": False, "originalIndexWritten": False}))
    finally:
        service.close()


if __name__ == "__main__":
    main()

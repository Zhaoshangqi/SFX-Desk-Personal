import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import time
import uuid
from contextlib import closing

import pytest

from test_search_history import history_module, history_paths, rows


WORKER = textwrap.dedent("""
    import json
    import pathlib
    import sys
    import threading
    from sfx_model_kit.search_history import SearchHistory

    database, journal, receipt_id, boundary, marker = sys.argv[1:]
    original_project = SearchHistory._project
    original_acknowledge = SearchHistory._acknowledge
    forever = threading.Event()

    def record_and_wait():
        pathlib.Path(marker).write_text(boundary, encoding='utf-8')
        forever.wait(30)

    def project(self, event):
        if boundary == 'accepted':
            forever.wait(30)
        original_project(self, event)
        if boundary == 'primary_commit':
            record_and_wait()

    def acknowledge(self, event):
        original_acknowledge(self, event)
        if boundary == 'ack':
            record_and_wait()

    SearchHistory._project = project
    SearchHistory._acknowledge = acknowledge
    history = SearchHistory(database, journal)
    receipt = history.enqueue({'query': 'crash recovery', 'mode': 'keyword'}, receipt_id)
    if boundary == 'accepted':
        record_and_wait()
    elif boundary == 'eof':
        print(json.dumps(history.close(timeout=10)), flush=True)
    else:
        forever.wait(30)
""")


@pytest.mark.parametrize("boundary", ["accepted", "primary_commit", "ack", "eof"])
def test_real_owned_process_crash_recovery(history_module, history_paths, tmp_path, boundary):
    database, journal = history_paths
    receipt_id = str(uuid.uuid4())
    marker = tmp_path / "boundary.txt"
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", WORKER, str(database), str(journal), receipt_id, boundary, str(marker)],
        cwd=database.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", creationflags=creationflags,
    )
    try:
        if boundary == "eof":
            stdout, stderr = process.communicate(timeout=60)
            assert process.returncode == 0, stderr
            assert json.loads(stdout)["drained"] is True
        else:
            deadline = time.monotonic() + 60
            while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            if not marker.exists():
                process.kill()
                stdout, stderr = process.communicate(timeout=5)
                pytest.fail(f"Worker missed {boundary}: {stdout} {stderr}")
            with closing(sqlite3.connect(journal)) as observer:
                state = observer.execute("SELECT state FROM events WHERE receipt_id=?", (receipt_id,)).fetchone()[0]
            assert state == ("committed" if boundary == "ack" else "pending")
            assert len(rows(database, "user_search_history")) == (0 if boundary == "accepted" else 1)
            process.kill()
            process.communicate(timeout=5)
        reopened = history_module.SearchHistory(database, journal)
        try:
            assert reopened.flush(timeout=10)["drained"] is True
            receipt = reopened.receipt(receipt_id)
            assert receipt["state"] == "committed"
            assert receipt["durable"] is True
            assert len(rows(database, "search_history")) == 1
            assert len(rows(database, "user_search_history")) == 1
            assert rows(database, "search_history")[0][2] == receipt["usedAt"]
            assert rows(database, "user_search_history")[0][2] == receipt["usedAt"]
        finally:
            reopened.close()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)

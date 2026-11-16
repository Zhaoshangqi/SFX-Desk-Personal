import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from quality_source_snapshot import capture_sqlite_snapshot


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows read-sharing pin")


def test_committed_wal_is_copied_without_source_sqlite_access(tmp_path):
    source = tmp_path / "source.sqlite3"
    program = "import os, sqlite3, sys; connection=sqlite3.connect(sys.argv[1]); connection.execute('PRAGMA journal_mode=WAL'); connection.execute('PRAGMA wal_autocheckpoint=0'); connection.execute('CREATE TABLE proof(value)'); connection.execute('INSERT INTO proof VALUES(73)'); connection.commit(); os._exit(0)"
    subprocess.run([sys.executable, "-B", "-c", program, str(source)], check=True, timeout=30,
                   creationflags=subprocess.CREATE_NO_WINDOW, env=dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path)))
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in tmp_path.glob("source.sqlite3*")}
    assert source.with_name(source.name + "-wal").is_file()
    destination = tmp_path / "copy/source.sqlite3"
    manifest = capture_sqlite_snapshot(source, destination)
    assert manifest["files"]["-wal"]["sha256"] == before[source.name + "-wal"]
    assert not destination.with_name(destination.name + "-shm").exists()
    with sqlite3.connect(destination) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT value FROM proof").fetchone()[0] == 73
    after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in tmp_path.glob("source.sqlite3*")}
    assert before == after
    assert capture_sqlite_snapshot(source) == manifest


def test_existing_writer_handle_fails_closed(tmp_path):
    source = tmp_path / "source.sqlite3"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE proof(value)")
        connection.commit()
        with pytest.raises(OSError):
            capture_sqlite_snapshot(source, tmp_path / "copy/source.sqlite3")


def test_snapshot_never_overwrites_an_existing_destination(tmp_path):
    source = tmp_path / "source.sqlite3"
    source.write_bytes(b"source bytes")
    destination = tmp_path / "copy/source.sqlite3"
    destination.parent.mkdir()
    destination.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        capture_sqlite_snapshot(source, destination)
    assert destination.read_bytes() == b"keep"

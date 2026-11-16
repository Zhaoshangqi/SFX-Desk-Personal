import sqlite3
from pathlib import Path
from types import SimpleNamespace

from sfx_model_kit.desktop_indexer import IndexManager


def test_recovery_does_not_claim_the_user_closed_the_window(tmp_path):
    database = tmp_path / "jobs.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE ai_jobs(id TEXT,state TEXT,error TEXT)")
        connection.executemany("INSERT INTO ai_jobs VALUES(?,?,?)", [
            ("active", "scanning", ""),
            ("legacy", "paused", "应用上次退出，可继续任务"),
            ("manual", "paused", "manual pause"),
            ("complete", "completed", ""),
        ])
    IndexManager(SimpleNamespace(database=database))
    with sqlite3.connect(database) as connection:
        rows = {row[0]: row[1:] for row in connection.execute("SELECT * FROM ai_jobs")}
    for key in ("active", "legacy"):
        assert rows[key][0] == "paused"
        assert "应用上次退出" not in rows[key][1]
        assert "后台" in rows[key][1]
    assert rows["manual"] == ("paused", "manual pause")
    assert rows["complete"] == ("completed", "")

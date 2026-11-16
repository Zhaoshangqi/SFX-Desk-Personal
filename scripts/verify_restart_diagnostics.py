import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

import psutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    package = args.package.resolve(strict=True)
    output = args.output.resolve()
    assert package.is_relative_to(project / "portable-candidates")
    assert output.is_relative_to(project / ".cache")
    data = output / "data"
    binding = json.loads((package / "data-location.json").read_text(encoding="utf8"))
    assert Path(binding["dataRoot"]).resolve() == data
    assert not (data / "app.sqlite3").exists(), "QA requires an empty isolated profile"
    output.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(data / "app.sqlite3") as connection:
        schemas = package / "resources/worker/_internal/sfx_model_kit"
        for name in ("desktop_initial_schema.sql", "desktop_schema.sql"):
            connection.executescript((schemas / name).read_text(encoding="utf8"))
    environment = dict(os.environ, SFX_DISABLE_SEARCH_WARMUP="1", TEMP=str(output), TMP=str(output))
    environment.pop("SFX_DESK_DATA_ROOT", None)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    app = subprocess.Popen([str(package / "SFX Desk Personal.exe")], cwd=package,
                           env=environment, startupinfo=startup)
    root = psutil.Process(app.pid)
    descendants = []
    report = {"passed": False, "desktopPid": app.pid, "dataRoot": str(data)}
    try:
        deadline = time.monotonic() + 90
        records = []
        while time.monotonic() < deadline:
            assert app.poll() is None, "Isolated desktop exited before ready"
            log = data / "logs/worker-lifecycle.jsonl"
            if log.exists():
                records = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
                if any(record["event"] == "ready" for record in records):
                    break
            time.sleep(.2)
        assert any(record["event"] == "spawned" for record in records), records
        ready = next(record for record in records if record["event"] == "ready")
        assert ready["desktopPid"] == app.pid
        worker = psutil.Process(ready["workerPid"])
        assert worker.ppid() == app.pid
        assert Path(worker.exe()).resolve() == package / "resources/worker/sfx-worker.exe"
        with sqlite3.connect(data.joinpath("app.sqlite3").as_uri() + "?mode=ro", uri=True) as connection:
            assert connection.execute("SELECT count(*) FROM audio_files").fetchone()[0] == 0
        descendants = root.children(recursive=True)
        report.update(passed=True, events=records)
    finally:
        if app.poll() is None:
            descendants = root.children(recursive=True)
            app.terminate()
            app.wait(timeout=15)
        for child in reversed(descendants):
            try:
                if child.is_running():
                    child.kill()
                child.wait(timeout=10)
            except psutil.NoSuchProcess:
                pass
        report["exitCode"] = app.returncode
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    assert report["passed"]
    print(json.dumps({"passed": True, "report": str(output / "report.json")}), flush=True)


if __name__ == "__main__":
    main()

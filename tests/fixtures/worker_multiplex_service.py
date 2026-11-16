import argparse
from pathlib import Path
import sqlite3
import sys
import time

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_worker import serve


class BarrierService(DesktopService):
    def preview(self, file_id):
        marker_root = self.data_root.parent
        (marker_root / "entered").write_text(str(file_id), encoding="utf-8")
        deadline = time.monotonic() + 30
        while not (marker_root / "release").exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("Rust integration did not release the media barrier")
            time.sleep(0.01)
        return {"fileId": file_id, "released": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    args = parser.parse_args()
    data = args.data.resolve()
    if data.drive.lower() != "e:":
        raise ValueError("Integration fixtures must stay on E:")
    data.mkdir(parents=True, exist_ok=True)
    database = data / "app.sqlite3"
    if database.exists():
        raise ValueError("Integration fixture refuses to reuse an existing database")
    project = Path(__file__).resolve().parents[2]
    with sqlite3.connect(database) as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    sys.stdout.reconfigure(encoding="utf-8", newline="\n", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8")
    service = BarrierService(data, args.models)
    try:
        serve(sys.stdin.buffer, sys.stdout, service)
    finally:
        service.close()


if __name__ == "__main__":
    main()

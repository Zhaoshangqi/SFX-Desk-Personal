import json
import time
from pathlib import Path

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest


def main():
    project = Path(__file__).resolve().parents[1]
    service = DesktopService(project / "portable/SFX Desk Personal/data", project / "models")
    report = {"health": service.health(), "searches": []}
    for mode, query in [("keyword", "fire whoosh"), ("semantic", "A large fireball whooshes past"), ("hybrid", "metal door slam")]:
        result = service.search(query, mode=mode, limit=5)
        report["searches"].append({"mode": mode, "query": query, "result": result})
        print(json.dumps({"mode": mode, "elapsedMs": result["elapsedMs"], "warning": result["warning"], "names": [item["fileName"] for item in result["results"]]}, ensure_ascii=True), flush=True)
        if result["warning"] or not result["results"]:
            raise RuntimeError("Live search failed")
    selected = report["searches"][0]["result"]["results"][0]
    report["referenceSearch"] = service.search(mode="audio", reference_id=selected["id"], limit=5)
    report["ucs"] = service.classify(selected["id"])
    source = service.file_path(selected["id"])
    before = (source.stat().st_mtime_ns, digest(source))
    report["preview"] = service.preview(selected["id"])
    export_root = service.data_root / "exports" / "verification"
    export_root.mkdir(parents=True, exist_ok=True)
    report["export"] = service.export([selected["id"]], str(export_root))
    report["sourceUnchanged"] = before == (source.stat().st_mtime_ns, digest(source))
    report["preview"]["peakCount"] = len(report["preview"].pop("peaks"))
    report["categoryCount"] = len(service.facets()["categories"])
    (project / "reports/desktop-live-2026-09-07.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"sourceUnchanged": report["sourceUnchanged"], "preview": report["preview"], "export": report["export"], "categoryCount": report["categoryCount"]}), flush=True)
    service.close()


if __name__ == "__main__":
    main()

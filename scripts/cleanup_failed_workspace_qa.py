import argparse
import json
from pathlib import Path

from sfx_model_kit.library_workspaces import LibraryWorkspaces


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    report_path = arguments.report.resolve(strict=True)
    if project.drive.lower() != "e:" or not report_path.is_relative_to(project / ".cache"):
        raise ValueError("Only an isolated E-drive QA report is allowed")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    profile = Path(report["profile"]).resolve(strict=True)
    if not report_path.is_relative_to(profile) or not profile.is_relative_to(project / ".cache"):
        raise ValueError("Report/profile mismatch")
    if report.get("sourceUnchanged") is not True or report["cleanup"]["remainingOwnedPids"] or report["cleanup"]["exitCode"] != 0:
        raise ValueError("Source and stopped-owner proof required")
    database = profile / "app.sqlite3"
    if database.resolve(strict=True) != database or database.stat().st_nlink != 1:
        raise ValueError("Catalog must not alias another file")
    evidence = report["libraryWorkspaces"]
    owned = [evidence[key] for key in ("fixture", "empty")]
    for group, suffix in zip(owned, ("fixture", "empty")):
        if group["name"] != evidence["prefix"] + "-" + suffix or group["libraryIds"] != ([report["library"]["id"]] if suffix == "fixture" else []):
            raise ValueError("Owned group receipt mismatch")
    store = LibraryWorkspaces(database)
    before = store.list()
    expected = {group["id"]: group for group in evidence["baseline"]["workspaces"] + owned}
    if {group["id"]: group for group in before["workspaces"]} != expected or before["activeId"] not in [None, *(group["id"] for group in owned)]:
        raise ValueError("QA state changed; refusing cleanup")
    store.select(None)
    for group in owned:
        store.delete(group["id"])
    after = store.list()
    if after != evidence["baseline"]:
        raise ValueError("Cleanup did not restore the exact original state")
    print(json.dumps({"report": str(report_path), "removedOwnedIds": [group["id"] for group in owned], "restored": after}))


if __name__ == "__main__":
    main()

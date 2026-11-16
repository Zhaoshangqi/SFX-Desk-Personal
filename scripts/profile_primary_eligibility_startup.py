import argparse
import hashlib
import json
from pathlib import Path
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--compare-to")
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    profile = (project / arguments.profile).resolve(strict=True)
    if profile.drive.lower() != "e:" or not profile.is_relative_to(project / ".cache"):
        raise ValueError("Only an existing isolated E-drive cache profile may be benchmarked")
    if not arguments.label.replace("-", "").isalnum():
        raise ValueError("Invalid report label")
    output = profile / (arguments.label + ".json")
    if output.exists():
        raise ValueError("Refusing to overwrite benchmark evidence")
    database = profile / "app.sqlite3"
    if database.resolve(strict=True).parent != profile or database.stat().st_nlink != 1:
        raise ValueError("The isolated catalog must not alias another profile")
    started = time.perf_counter()
    from sfx_model_kit.desktop_service import DesktopService
    import_ms = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    service = DesktopService(profile, project / "models")
    construction_ms = (time.perf_counter() - started) * 1000
    cache = service.primary_eligibility_cache
    eligibility_ms = []
    original = cache.eligible_ids

    def measured(*args, **kwargs):
        started = time.perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            eligibility_ms.append((time.perf_counter() - started) * 1000)

    cache.eligible_ids = measured
    try:
        started = time.perf_counter()
        result = service.search(query="", mode="keyword", limit=200)
        browse_ms = (time.perf_counter() - started) * 1000
        statistics = cache.statistics
        rows = service.search_sessions.get(result["sessionId"]).rows
        full_order = rows["id"].tolist()
        pages = {}
        for offset in sorted({0, 200, max(0, result["total"] - 200)}):
            page = result if offset == 0 else service.search(session_id=result["sessionId"], offset=offset, limit=200)
            pages[str(offset)] = [row["id"] for row in page["results"]]
            assert pages[str(offset)] == full_order[offset:offset + 200]
        assert service.runtime is None and service.model_hashes is None and service.translator is None
        assert service.jobs.thread is None
        report = {"profile": str(profile), "importMs": import_ms, "constructionMs": construction_ms,
                  "firstBrowseMs": browse_ms, "eligibilityMs": eligibility_ms[0], "statistics": statistics,
                  "total": result["total"], "fullOrder": full_order, "pages": pages,
                  "rankRowsSha256": hashlib.sha256(rows.tobytes()).hexdigest(),
                  "scope": "Fresh Python process; no OS cache flush, models, warmup, audio scan or app. "
                           "First browse includes eligibility cache loading/validation/publication."}
        if arguments.compare_to:
            reference = (profile / arguments.compare_to).resolve(strict=True)
            if reference.parent != profile:
                raise ValueError("Comparison must remain within the isolated profile")
            previous = json.loads(reference.read_text(encoding="utf-8"))
            for key in ("total", "fullOrder", "pages", "rankRowsSha256"):
                assert report[key] == previous[key], key
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in report.items() if key not in ("fullOrder", "pages")}))
    finally:
        service.close()


if __name__ == "__main__":
    main()

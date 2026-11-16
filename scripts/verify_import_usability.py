import argparse
from contextlib import closing
import json
from pathlib import Path, PureWindowsPath
import sqlite3
import time
import uuid

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, digest
from sfx_model_kit.import_metadata import FIELDS


def verify_projection(database, source):
    with closing(sqlite3.connect((source / "soundseeker.db").as_uri() + "?mode=ro&immutable=1", uri=True)) as snapshot, connect(database) as connection:
        snapshot.row_factory = sqlite3.Row
        expected_rows = snapshot.execute("SELECT * FROM audio_files ORDER BY id")
        actual_rows = connection.execute("SELECT a.path,a.file_name,a.size_bytes," + ",".join("d." + field for field in FIELDS) + " FROM audio_files a JOIN audio_details d ON d.file_id=a.id ORDER BY d.source_id")
        count = 0
        for expected in expected_rows:
            actual = actual_rows.fetchone()
            assert actual is not None
            metadata = {key: expected[key] for key in expected.keys() if not isinstance(expected[key], bytes)}
            values = (str(PureWindowsPath(expected["file_path"])), expected["file_name"], expected["file_size"] or 0,
                      expected["id"], expected["duration_ms"], expected["sample_rate"], expected["channels"],
                      expected["sm_description"] or expected["ucs_description"] or "", expected["sm_keywords"] or expected["search_text"] or "",
                      expected["vendor"] or expected["ixml_vendor"] or "", expected["library_name"] or "", expected["cls_ucs_catid"] or "",
                      expected["derived_ucs_category"] or expected["cls_ucs_category"] or "", expected["derived_ucs_subcategory"] or "",
                      expected["cls_ucs_confidence"], json.dumps(metadata, ensure_ascii=False))
            assert tuple(actual) == values, expected["id"]
            count += 1
        assert actual_rows.fetchone() is None
        ordered_ids = [row[0] for row in connection.execute("SELECT d.source_id FROM vector_rows v JOIN audio_details d ON d.file_id=v.file_id ORDER BY v.row_index")]
        assert ordered_ids == (source / "ids.txt").read_text(encoding="utf-8").splitlines()
        assert connection.execute("SELECT count(*) FROM detail_fts").fetchone()[0] == count
        connection.execute("INSERT INTO detail_fts(detail_fts) VALUES('integrity-check')")
        return {"catalogRows": count, "orderedVectors": len(ordered_ids), "all13MetadataFieldsExact": True, "ftsIntegrity": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    arguments = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    source = arguments.source.resolve()
    models = arguments.models.resolve()
    if not source.is_relative_to(project / "personal-data") or not models.is_relative_to(project):
        parser.error("Use the owned personal-data snapshot and project models only")
    meta = json.loads((source / "meta.json").read_text(encoding="utf-8"))
    assert (meta["count"], meta["searchable_count"]) == (157738, 157518), "This evidence requires the diagnosed Boom Library snapshot"
    before = {name: digest(source / name) for name in ("meta.json", "ids.txt", "soundseeker.db", "vectors.bin")}
    qa = project / ".cache" / ("import-usability-" + uuid.uuid4().hex)
    data = qa / "data"
    data.mkdir(parents=True)
    with closing(sqlite3.connect(data / "app.sqlite3")) as connection:
        connection.executescript((project / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text(encoding="utf-8"))
    started = time.perf_counter()
    service = DesktopService(data, models)
    startup_seconds = time.perf_counter() - started
    try:
        results = []
        for phase in ("firstImport", "unchangedReimport"):
            started = time.perf_counter()
            result = service.import_index(str(source), str(models))
            results.append({"phase": phase, "seconds": time.perf_counter() - started, "result": result})
            print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        assert not results[0]["result"]["reused"] and results[1]["result"]["reused"]
        assert results[0]["result"]["generationId"] == results[1]["result"]["generationId"]
        verification = verify_projection(service.database, source)
        categories = service.facets()["categories"]
        translated = sum(bool(row["categoryZh"]) for row in categories)
        with connect(service.database) as connection:
            assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 1
        assert before == {name: digest(source / name) for name in before}
        report = {"qaRoot": str(qa), "source": str(source), "sourceSha256": before, "startupSeconds": startup_seconds,
                  "timingsIncludeModelHashChecks": True, "runsPerCase": 1, "oldVersionTimingComparison": False,
                  "runs": results, "verification": verification, "translatedFacetRows": translated,
                  "totalFacetRows": len(categories), "sourceUnchanged": True, "uiVerified": False}
        (qa / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()

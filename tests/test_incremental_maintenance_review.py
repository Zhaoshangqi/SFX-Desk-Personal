from contextlib import contextmanager
import hashlib
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit import index_compaction, index_maintenance
from sfx_model_kit.desktop_indexer import ScanInterrupted
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_index_progress_regressions import harness


@pytest.fixture
def make_catalog(tmp_path):
    assert tmp_path.drive.upper() == "E:"
    database = tmp_path / "review.sqlite3"
    package = Path(index_compaction.__file__).parent
    with connect(database) as connection:
        connection.executescript((package / "desktop_initial_schema.sql").read_text())
        connection.executescript((package / "desktop_schema.sql").read_text())
        connection.execute(
            "INSERT INTO libraries(id,name,root_path,created_at,updated_at) "
            "VALUES('library','Review',?,'now','now')", (str(tmp_path),))

    def create(generations, rows):
        sources = []
        with connect(database) as connection:
            for generation in range(generations):
                identifier = f"source-{generation:04d}"
                matrix = np.zeros((rows, 512), dtype="<f4")
                matrix[:, generation % 512] = 1
                path = tmp_path / f"{identifier}.bin"
                matrix.tofile(path)
                sources.append((path, hashlib.sha256(matrix.tobytes()).hexdigest()))
                first_id = generation * rows + 1
                connection.executemany(
                    "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,"
                    "size_bytes,modified_ns,created_at) VALUES(?,'library',?,?,'fixture','wav',?,1,1,'now')",
                    [(file_id, str(tmp_path / f"{file_id}.wav"), f"{file_id}.wav", str(tmp_path))
                     for file_id in range(first_id, first_id + rows)])
                connection.execute(
                    "INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,"
                    "row_count,matrix_path,created_at) VALUES(?,'library','clap-lora-v3',512,'active',?,?,'now')",
                    (identifier, rows, str(path)))
                connection.executemany("INSERT INTO vector_rows VALUES(?,?,?)",
                                       [(identifier, offset, first_id + offset) for offset in range(rows)])
        return database, tmp_path, sources

    return create


def assert_sources_unchanged(sources):
    for path, expected in sources:
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == expected


@pytest.mark.parametrize("generations,rows,budget", [
    (64, 1, 16384), (64, 256, 16384),
    (4, 257, 16384), (4, 4096, 16384),
    (4, 4097, 65536), (4, 16384, 65536),
])
def test_all_tiers_end_to_end_at_both_source_size_boundaries(make_catalog, generations, rows, budget):
    database, root, sources = make_catalog(generations, rows)
    maintenance = index_maintenance.IncrementalMaintenance(database, root)
    checkpoints = []

    def yield_outside_transaction():
        with sqlite3.connect(database, timeout=.1) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE libraries SET name=name WHERE id='library'")
        checkpoints.append(True)

    result = maintenance.step("library", yield_outside_transaction)
    assert result["state"] == "completed"
    assert result["sourceGenerations"] == generations <= 128
    assert result["rows"] == generations * rows <= budget
    assert result["bytes"] == result["rows"] * 512 * 4
    assert len(checkpoints) >= generations + 2
    with connect(database) as connection:
        active = connection.execute("SELECT * FROM vector_generations WHERE state='active'").fetchall()
        assert len(active) == 1
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='retired'").fetchone()[0] == generations
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        mappings = connection.execute("SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index",
                                      (result["generationId"],)).fetchall()
        assert [tuple(row) for row in mappings] == [(offset, offset + 1) for offset in range(generations * rows)]
        with Path(active[0]["matrix_path"]).open("rb") as merged:
            for path, expected in sources:
                assert merged.read(path.stat().st_size) == path.read_bytes()
            assert merged.read(1) == b""
    assert_sources_unchanged(sources)
    assert maintenance.step("library", yield_outside_transaction) == {"state": "deferred"}
    assert maintenance.last_status["library"] == result


@pytest.mark.parametrize("cancel_at", [2, 3, 4])
def test_cancelled_candidate_is_removed_without_touching_sources(make_catalog, cancel_at):
    database, root, sources = make_catalog(2, 2)
    calls = []

    def cancel():
        calls.append(True)
        if len(calls) == cancel_at:
            raise ScanInterrupted()

    with pytest.raises(ScanInterrupted):
        index_compaction.compact_library(database, root, "library", min_generations=2,
                                         background_checkpoint=cancel)
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 2
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 4
    assert_sources_unchanged(sources)
    candidates = root / "libraries" / "library" / "generations"
    assert not candidates.exists() or not list(candidates.iterdir()), "Unpublished candidate leaked after cancellation"


@pytest.mark.parametrize("rows", [2, 257])
def test_request_cancellation_inside_publication_rolls_back_and_releases_writer(make_catalog, monkeypatch, rows):
    database, root, sources = make_catalog(2, rows)
    context = RequestContext()
    publication = []
    original_connect = index_compaction.connect

    @contextmanager
    def traced_connect(path):
        with original_connect(path) as connection:
            def trace(statement):
                if statement.startswith("INSERT INTO vector_rows"):
                    publication.append(True)
                    context.cancel()

            connection.set_trace_callback(trace)
            yield connection

    monkeypatch.setattr(index_compaction, "connect", traced_connect)
    with request_context(context), pytest.raises(RequestCancelled):
        index_compaction.compact_library(database, root, "library", min_generations=2, max_source_rows=512)
    assert publication
    with sqlite3.connect(database, timeout=.1) as connection:
        connection.execute("BEGIN IMMEDIATE")
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 2
        assert connection.execute("SELECT count(*) FROM vector_generations").fetchone()[0] == 2
    assert_sources_unchanged(sources)


def test_real_missing_source_error_is_deferred_and_preserves_active_mappings(make_catalog):
    database, root, sources = make_catalog(64, 1)
    sources[0][0].unlink()
    maintenance = index_maintenance.IncrementalMaintenance(database, root, check_every=1)
    result = maintenance.step("library", lambda: None)
    assert result["state"] == "deferred_error"
    assert result["error"]
    assert maintenance.step("library", lambda: None) == {"state": "deferred"}
    assert maintenance.last_status["library"] == result
    with connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_generations WHERE state='active'").fetchone()[0] == 64
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 64
    assert_sources_unchanged(sources[1:])


def test_scan_completes_with_visible_maintenance_storage_error(harness, monkeypatch):
    def failed_storage(*args):
        raise OSError("review fixture: maintenance storage unavailable")

    monkeypatch.setattr(index_maintenance.IncrementalMaintenance, "_step", failed_storage)
    job = harness.run("maintenance-storage-error")
    assert job["state"] == "completed"
    assert job["completed"] == 1
    assert job["failed"] == 0
    assert job["progress"]["vectors"]["written"] == 1
    assert job["progress"]["maintenance"] == {
        "state": "deferred_error", "error": "review fixture: maintenance storage unavailable",
    }
    with connect(harness.database) as connection:
        assert connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0] == 1


def test_publication_revalidation_does_not_scan_unselected_library_generations(make_catalog, monkeypatch):
    database, root, sources = make_catalog(2, 2)
    with connect(database) as connection:
        connection.executemany(
            "INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,"
            "row_count,matrix_path,created_at) VALUES(?,'library','clap-lora-v3',512,'active',65536,?,'now')",
            [(f"unselected-{number:04d}", str(root / "unselected.bin")) for number in range(256)])
    examined = []
    original_connect = index_compaction.connect

    @contextmanager
    def tracked_connect(path):
        with original_connect(path) as connection:
            publishing = False

            def execute(statement, *args):
                nonlocal publishing
                if statement == "BEGIN IMMEDIATE":
                    publishing = True
                cursor = connection.execute(statement, *args)
                if publishing and statement.startswith("SELECT g.*"):
                    def counted_rows():
                        for row in cursor:
                            examined.append(row["id"])
                            yield row

                    return counted_rows()
                return cursor

            yield SimpleNamespace(execute=execute, executemany=connection.executemany)

    monkeypatch.setattr(index_compaction, "connect", tracked_connect)
    result = index_compaction.compact_library(database, root, "library", min_generations=2, max_generations=128)
    assert result["state"] == "completed"
    assert_sources_unchanged(sources)
    assert len(examined) <= 128, f"Write transaction revalidated {len(examined)} generations for two sources"
    assert set(examined) == {"source-0000", "source-0001"}

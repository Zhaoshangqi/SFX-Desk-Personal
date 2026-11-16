import importlib.util
import builtins
import platform
import sqlite3
import sys
import uuid
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def benchmark(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "scripts/benchmark_search_scopes.py"
    spec = importlib.util.spec_from_file_location("scope_benchmark_under_test", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "QA_DATA", tmp_path)
    for name in ("app.sqlite3", "search-history.sqlite3"):
        (tmp_path / name).touch()
    return module


def helper(benchmark, name):
    function = getattr(benchmark, name, None)
    assert callable(function), f"Benchmark needs {name} to enforce the audited contract"
    return function


def test_catalog_preflight_import_uses_local_windows_version_probe(benchmark, monkeypatch):
    observed = []
    original_import = builtins.__import__

    class ImportObserved(Exception):
        pass

    def forbidden_probe(*args, **kwargs):
        pytest.fail("External Windows version probe was reached during preflight")

    def import_probe(name, *args, **kwargs):
        if name == "sfx_model_kit.search_identity":
            observed.append(platform._syscmd_ver())
            raise ImportObserved()
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(platform, "_syscmd_ver", forbidden_probe)
    monkeypatch.setattr(builtins, "__import__", import_probe)
    with pytest.raises(ImportObserved):
        benchmark.catalog_state()
    major, minor, build = sys.getwindowsversion().platform_version
    assert observed == [("Windows", str(major), f"{major}.{minor}.{build}")]
    assert platform._syscmd_ver is forbidden_probe


@pytest.mark.parametrize("name", ["app.sqlite3", "search-history.sqlite3"])
@pytest.mark.parametrize("form", ["path", "raw", "ro", "rw"])
def test_exact_disk_targets_allowed_with_attachment_denied(benchmark, name, form):
    path = benchmark.QA_DATA / name
    target = path if form == "path" else str(path) if form == "raw" else path.as_uri() + "?mode=" + form
    with helper(benchmark, "database_guards")():
        with closing(sqlite3.connect(target, uri=form in ("ro", "rw"))) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)
            for statement in ("ATTACH DATABASE ':memory:' AS forbidden", "DETACH DATABASE main"):
                with pytest.raises(sqlite3.DatabaseError, match="authorized"):
                    connection.execute(statement)


def test_memory_is_separate_and_still_denies_attachment(benchmark):
    with helper(benchmark, "database_guards")():
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("CREATE TABLE probe(value)")
            with pytest.raises(sqlite3.DatabaseError, match="authorized"):
                connection.execute("ATTACH DATABASE ? AS forbidden", (str(benchmark.QA_DATA / "app.sqlite3"),))


@pytest.mark.parametrize("target", [
    "other.sqlite3", "search-tree.sqlite3", "app.sqlite3-wal", "app.sqlite3-shm",
    "app.sqlite3-journal", "relative", "original", "personal", "rwc", "extra", "duplicate",
    "memory-uri", "encoded", "dotdot", "empty", "bytes",
])
def test_other_paths_and_uri_spellings_fail_closed(benchmark, target):
    root = benchmark.QA_DATA
    primary = root / "app.sqlite3"
    targets = {
        "relative": "app.sqlite3", "original": r"D:\seekersuoyin\app.sqlite3",
        "personal": str(benchmark.PERSONAL_DATA / "app.sqlite3"),
        "rwc": primary.as_uri() + "?mode=rwc", "extra": primary.as_uri() + "?mode=rw&cache=shared",
        "duplicate": primary.as_uri() + "?mode=ro&mode=rw", "memory-uri": "file::memory:?cache=shared",
        "encoded": primary.as_uri().replace("app.sqlite3", "%61pp.sqlite3") + "?mode=ro",
        "dotdot": str(root / "unused" / ".." / "app.sqlite3"), "empty": "", "bytes": bytes(primary),
    }
    with helper(benchmark, "database_guards")():
        with pytest.raises(AssertionError, match="exact QA"):
            sqlite3.connect(targets.get(target, str(root / target)), uri=True)
    assert not (root / "other.sqlite3").exists()


def test_uri_requires_explicit_uri_flag(benchmark):
    target = (benchmark.QA_DATA / "app.sqlite3").as_uri() + "?mode=ro"
    with helper(benchmark, "database_guards")():
        with pytest.raises(AssertionError, match="uri=True"):
            sqlite3.connect(target)
        with closing(sqlite3.connect(target, 1, 0, "", True, sqlite3.Connection, 128, True)) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)


@pytest.mark.parametrize("name", ["app.sqlite3", "search-history.sqlite3"])
@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_redirected_databases_and_sidecars_rejected_before_open(benchmark, monkeypatch, name, suffix):
    redirected = benchmark.QA_DATA / (name + suffix)
    original_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        return benchmark.QA_DATA / "elsewhere" if path == redirected else original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(AssertionError, match="redirect"):
        with helper(benchmark, "database_guards")():
            sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")


def test_redirect_is_rechecked_on_each_connection(benchmark, monkeypatch):
    original_resolve = Path.resolve
    redirected = benchmark.QA_DATA / "search-history.sqlite3-wal"
    with helper(benchmark, "database_guards")():
        with closing(sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")):
            pass
        monkeypatch.setattr(Path, "resolve", lambda path, *args, **kwargs:
                            benchmark.QA_DATA / "elsewhere" if path == redirected else original_resolve(path, *args, **kwargs))
        with pytest.raises(AssertionError, match="redirect"):
            sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")


@pytest.mark.parametrize("name", ["app.sqlite3", "search-history.sqlite3-shm"])
def test_hardlinked_database_or_sidecar_rejected(benchmark, name):
    artifact = benchmark.QA_DATA / name
    if not artifact.exists():
        artifact.write_bytes(b"sidecar")
    (benchmark.QA_DATA / "alias").hardlink_to(artifact)
    with pytest.raises(AssertionError, match="link"):
        with helper(benchmark, "database_guards")():
            sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")


@pytest.mark.parametrize("table,state", [
    ("ai_jobs", "scanning"), ("ai_jobs", "indexing"), ("ai_jobs", "pausing"), ("ai_jobs", "cancelling"),
    ("render_jobs", "running"), ("render_jobs", "cancelling"),
])
def test_active_jobs_rejected_without_mutation(benchmark, table, state):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript("CREATE TABLE ai_jobs(state); CREATE TABLE render_jobs(state);")
        connection.execute(f"INSERT INTO {table} VALUES(?)", (state,))
        with pytest.raises(AssertionError, match="active"):
            helper(benchmark, "require_idle_jobs")(connection)
        assert connection.execute(f"SELECT state FROM {table}").fetchone() == (state,)


@pytest.mark.parametrize("render_exists", [False, True])
def test_idle_jobs_and_absent_render_table_allowed(benchmark, render_exists):
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript("CREATE TABLE ai_jobs(state); INSERT INTO ai_jobs VALUES('paused');")
        if render_exists:
            connection.executescript("CREATE TABLE render_jobs(state); INSERT INTO render_jobs VALUES('completed');")
        helper(benchmark, "require_idle_jobs")(connection)


def successful_flush():
    return {"drained": True, "countsKnown": True, "pending": 0, "failed": 0,
            "inFlight": False, "in_flight": False, "durable_deferred": 0, "outcome": "drained"}


def test_flush_does_not_require_close_only_state(benchmark):
    calls = []
    history = SimpleNamespace(
        flush=lambda *, timeout: calls.append(timeout) or successful_flush(),
        status=lambda receipt_ids: {"pending": 0, "failed": 0, "diagnostic": None, "receipts": []},
    )
    report = {}
    helper(benchmark, "drain_history")(history, report, "unit")
    assert len(calls) == 1 and 0 < calls[0] <= 10
    assert report["historyDrains"][0]["label"] == "unit"


@pytest.mark.parametrize("field,value", [("drained", False), ("countsKnown", False), ("pending", 1),
                                        ("failed", 1), ("inFlight", True), ("in_flight", True),
                                        ("durable_deferred", 1), ("outcome", "unverified")])
def test_unverified_or_deferred_drain_fails(benchmark, field, value):
    result = successful_flush() | {field: value}
    history = SimpleNamespace(flush=lambda **kwargs: result, status=lambda **kwargs:
                              {"pending": 0, "failed": 0, "diagnostic": None, "receipts": []})
    report = {}
    with pytest.raises(AssertionError, match="history"):
        helper(benchmark, "drain_history")(history, report, "unit")
    assert report["historyDrains"][0]["result"] == result


@pytest.mark.parametrize("change", [{"state": "pending"}, {"state": "unknown"}, {"durable": False},
                                   {"error": "failure"}, {"receiptId": str(uuid.uuid4())}])
def test_receipts_must_match_and_be_durably_committed(benchmark, change):
    receipt_id = str(uuid.uuid4())
    receipt = {"receiptId": receipt_id, "state": "committed", "durable": True, "error": None} | change
    history = SimpleNamespace(flush=lambda **kwargs: successful_flush(), status=lambda **kwargs:
                              {"pending": 0, "failed": 0, "diagnostic": None, "receipts": [receipt]})
    with pytest.raises(AssertionError, match="receipt"):
        helper(benchmark, "drain_history")(history, {}, "unit", receipt_ids=[receipt_id])


def test_close_requires_stopped_projector_and_closed_admission(benchmark):
    drain = helper(benchmark, "drain_history")
    for missing in ("projectorStopped", "admissionClosed"):
        result = successful_flush() | {"projectorStopped": True, "admissionClosed": True}
        result.pop(missing)
        history = SimpleNamespace(close=lambda **kwargs: result, status=lambda **kwargs:
                                  {"pending": 0, "failed": 0, "diagnostic": None, "receipts": []})
        with pytest.raises(AssertionError, match="history"):
            drain(history, {}, "close", closing=True)


@pytest.fixture
def real_history(benchmark):
    from sfx_model_kit.search_history import SearchHistory

    database = benchmark.QA_DATA / "app.sqlite3"
    journal = benchmark.QA_DATA / "search-history.sqlite3"
    journal.unlink()
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript("""
            CREATE TABLE search_history(query,mode,used_at,PRIMARY KEY(query,mode));
            CREATE TABLE user_search_history(signature PRIMARY KEY,options_json,used_at);
        """)
    history = SearchHistory(database, journal)
    try:
        yield history
    finally:
        history.close(timeout=2)


def test_real_async_history_drains_and_full_journal_changes_are_detected(benchmark, real_history):
    report = {}
    receipt = real_history.enqueue({"query": "metal", "mode": "keyword"})
    helper(benchmark, "drain_history")(real_history, report, "reference", receipt_ids=[receipt["receiptId"]])
    before = benchmark.history_hash()
    assert benchmark.history_hash() == before
    with closing(sqlite3.connect(benchmark.QA_DATA / "search-history.sqlite3")) as connection:
        with connection:
            connection.execute("UPDATE events SET options_json=options_json || ' '")
    assert benchmark.history_hash() != before
    helper(benchmark, "drain_history")(real_history, report, "close", closing=True)


def test_journal_highwater_participates_in_no_history_proof(benchmark, real_history):
    assert real_history.flush(timeout=2)["drained"] is True
    before = benchmark.history_hash()
    with closing(sqlite3.connect(benchmark.QA_DATA / "search-history.sqlite3")) as connection:
        with connection:
            connection.execute("UPDATE metadata SET high_water='2026-09-09T00:00:00.000000+00:00'")
    assert benchmark.history_hash() != before


def test_current_guard_reaches_real_history_and_identity_probe(benchmark):
    from sfx_model_kit.search_history import SearchHistory
    from sfx_model_kit.search_identity import expected_schema

    with closing(sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")) as connection:
        connection.executescript("""
            CREATE TABLE search_history(query,mode,used_at,PRIMARY KEY(query,mode));
            CREATE TABLE user_search_history(signature PRIMARY KEY,options_json,used_at);
        """)
    expected_schema.cache_clear()
    with benchmark.safety_guards({}, {"blockedCalls": 0, "readOnlyMemmaps": 0}):
        history = SearchHistory(benchmark.QA_DATA / "app.sqlite3", benchmark.QA_DATA / "search-history.sqlite3")
        try:
            assert len(expected_schema()) == 4
            receipt = history.enqueue({"query": "metal", "mode": "keyword"})
            assert history.flush(timeout=2)["drained"] is True
            assert history.receipt(receipt["receiptId"])["state"] == "committed"
        finally:
            assert history.close(timeout=2)["projectorStopped"] is True


def test_real_pending_writer_does_not_pass_drain(benchmark, real_history, monkeypatch):
    monkeypatch.setattr(benchmark, "HISTORY_TIMEOUT", 0.01, raising=False)
    with closing(sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")) as writer:
        writer.execute("BEGIN IMMEDIATE")
        try:
            receipt = real_history.enqueue({"query": "blocked", "mode": "keyword"})
            with pytest.raises(AssertionError, match="history"):
                helper(benchmark, "drain_history")(real_history, {}, "blocked", receipt_ids=[receipt["receiptId"]])
        finally:
            writer.rollback()
    monkeypatch.setattr(benchmark, "HISTORY_TIMEOUT", 2)
    helper(benchmark, "drain_history")(real_history, {}, "released", receipt_ids=[receipt["receiptId"]])


def test_manifest_covers_current_direct_helpers(benchmark):
    assert {"search_tree.py", "search_identity.py", "search_history.py", "request_context.py",
            "retrieval_policy.py", "search_personalization.py", "catalog_status.py"} <= set(benchmark.SOURCE_NAMES)


@pytest.fixture(params=[6, 7])
def catalog(benchmark, request):
    from test_catalog_status import INITIAL_SCHEMA, DESKTOP_SCHEMA, add_file, add_library

    with closing(sqlite3.connect(benchmark.QA_DATA / "app.sqlite3")) as connection:
        marker = f"VALUES({request.param},strftime('%Y-%m-%dT%H:%M:%fZ','now'));"
        connection.executescript(INITIAL_SCHEMA + DESKTOP_SCHEMA.split(marker, 1)[0] + marker)
        add_library(connection)
        add_file(connection, 1)
        connection.commit()
    benchmark.fixture_schema_version = request.param
    return benchmark


def test_catalog_evidence_includes_identity_and_fts_inputs(catalog):
    before = catalog.catalog_state()
    assert {"path", "size_bytes", "modified_ns"} <= before["files"][0].keys()
    assert [row[0] for row in before["schema6"]["migrations"]] == list(range(1, catalog.fixture_schema_version + 1))
    with closing(sqlite3.connect(catalog.QA_DATA / "app.sqlite3")) as connection:
        with connection:
            connection.execute("INSERT INTO detail_fts(rowid,file_name,description) VALUES(1,'one','changed')")
    after = catalog.catalog_state()
    assert before["keywordInputsSha256"] != after["keywordInputsSha256"]


@pytest.mark.parametrize("statement", ["DELETE FROM schema_migrations WHERE version=6",
                                     "DROP TRIGGER catalog_identity_update"])
def test_untrusted_schema_fails_before_service_initialization(catalog, statement):
    with closing(sqlite3.connect(catalog.QA_DATA / "app.sqlite3")) as connection:
        with connection:
            connection.execute(statement)
    with pytest.raises(AssertionError, match="schema6"):
        catalog.catalog_state()

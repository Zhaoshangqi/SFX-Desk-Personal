from contextlib import contextmanager

import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_search_performance import search_sql
from test_search_sessions import add_catalog


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize("sort", ["name", "relevance", "duration"])
def test_root_browse_reads_candidates_and_sort_fields_once(service, search_sql, mode, sort):
    add_catalog(service, 1050)
    result = service.search(query="", mode=mode, sort=sort, limit=1)
    assert result["total"] == 1053
    field = "d.duration_ms" if sort == "duration" else "a.file_name"
    reads = [sql for sql in search_sql if sql.startswith("SELECT a.id") and field in sql]
    assert len(reads) == 1
    assert "a.id IN (" not in reads[0]
    assert "a.available=1" in reads[0]
    assert reads[0].count("JOIN audio_details") == (1 if sort == "duration" else 0)
    if sort != "duration":
        assert "duration_ms" not in reads[0]


@pytest.mark.parametrize("sort", ["name", "relevance", "duration"])
def test_browse_sort_preserves_unicode_ties_and_missing_durations(service, sort):
    add_catalog(service, 5)
    names = ["Straße.wav", "STRASSE.wav", "ß.wav", "ss.wav", "Écho.wav", "E\u0301cho.wav", "中.wav", "z.wav"]
    durations = [None, 0, 7, 7, 2, None, 1, 0]
    with connect(service.database) as connection:
        ids = [row[0] for row in connection.execute("SELECT id FROM audio_files ORDER BY id")]
        connection.executemany("UPDATE audio_files SET file_name=? WHERE id=?", zip(names, ids))
        connection.executemany("INSERT INTO audio_details(file_id,duration_ms) VALUES(?,?) ON CONFLICT(file_id) DO UPDATE SET duration_ms=excluded.duration_ms", zip(ids, durations))
    catalog = list(zip(ids, names, durations))
    ordered = sorted(catalog, key=lambda row: (row[2] is None, row[2] or 0, row[0]) if sort == "duration" else (row[1].casefold(), row[0]))
    first = service.search(sort=sort, limit=2)
    pages = [service.search(session_id=first["sessionId"], offset=offset, limit=2) for offset in range(0, len(ids), 2)]
    assert [item["id"] for page in pages for item in page["results"]] == [row[0] for row in ordered]
    assert all(item["score"] is None for page in pages for item in page["results"])
    assert service.search(session_id=first["sessionId"], offset=len(ids))["results"] == []


@pytest.mark.parametrize("sort", ["name", "duration"])
@pytest.mark.parametrize("filters", [
    {"favorite": True}, {"tag": "browse-only"}, {"ucs": "BROWSE"},
    {"channels": 2}, {"minDuration": 2}, {"maxDuration": .25},
    {"extension": "flac"},
])
def test_single_read_browse_keeps_filters_and_fresh_values(service, search_sql, sort, filters):
    with connect(service.database) as connection:
        selected = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
        connection.execute("INSERT INTO favorites(file_id) VALUES(?)", (selected,))
        connection.execute("INSERT INTO file_tags VALUES(?,'browse-only')", (selected,))
        connection.execute("UPDATE audio_details SET ucs_catid='BROWSE',channels=2,duration_ms=? WHERE file_id=?", (100 if "maxDuration" in filters else 3000, selected))
        connection.execute("UPDATE audio_files SET extension='flac' WHERE id=?", (selected,))
    first = service.search(filters=filters, sort=sort)
    assert [row["id"] for row in first["results"]] == [selected]
    field = "d.duration_ms" if sort == "duration" else "a.file_name"
    reads = [sql for sql in search_sql if sql.startswith("SELECT a.id") and field in sql]
    assert len(reads) == 1
    assert "a.id IN (" not in reads[0]
    assert reads[0].count("JOIN audio_details") <= 1
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET available=0 WHERE id=?", (selected,))
    assert service.search(filters=filters, sort=sort)["total"] == 0


@pytest.mark.parametrize("sort", ["name", "duration"])
def test_narrow_parent_browse_retains_matched_only_sort_reads(service, search_sql, sort):
    add_catalog(service, 1050)
    parent = service.search("metal", mode="keyword", limit=1)
    search_sql.clear()
    child = service.search(within_session=parent["sessionId"], sort=sort)
    assert child["total"] == child["scopeTotal"] == 1
    assert child["results"][0]["id"] == parent["results"][0]["id"]
    field = "d.duration_ms" if sort == "duration" else "a.file_name"
    reads = [sql for sql in search_sql if sql.startswith("SELECT a.id") and field in sql]
    assert reads and all("a.id IN (" in sql for sql in reads)


def test_random_root_browse_does_not_fetch_unused_sort_metadata(service, search_sql):
    result = service.search(sort="random")
    assert result["total"] == 3
    reads = [sql for sql in search_sql if sql.startswith("SELECT a.id")]
    assert not any("a.file_name" in sql or "d.duration_ms" in sql for sql in reads)


def test_root_browse_cancellation_stops_before_next_fetch_or_publication(service, monkeypatch):
    add_catalog(service, 1050)
    context = RequestContext()
    reads = []
    original = desktop_service.catalog_read

    class CancelAfterBatch:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchmany(self, size):
            assert 1 <= size <= 512
            reads.append(size)
            assert len(reads) == 1
            rows = self.cursor.fetchmany(size)
            context.cancel()
            return rows

    class ObservedConnection:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, sql, parameters=()):
            cursor = self.connection.execute(sql, parameters)
            if sql.startswith("SELECT a.id,a.file_name") and "a.id IN (" not in sql:
                return CancelAfterBatch(cursor)
            return cursor

        def __getattr__(self, name):
            return getattr(self.connection, name)

    @contextmanager
    def observed(database):
        with original(database) as connection:
            yield ObservedConnection(connection)

    monkeypatch.setattr(desktop_service, "catalog_read", observed)
    with request_context(context), pytest.raises(RequestCancelled):
        service.search(sort="name")
    assert len(reads) == 1
    assert not service.search_sessions.snapshots


def test_new_browse_sees_renamed_sort_fields_without_reordering_old_snapshot(service):
    original = service.search(sort="name")
    last = original["results"][-1]["id"]
    with connect(service.database) as connection:
        connection.execute("UPDATE audio_files SET file_name='000-first.wav' WHERE id=?", (last,))
    assert service.search(sort="name")["results"][0]["id"] == last
    restored = service.search(session_id=original["sessionId"])
    assert [row["id"] for row in restored["results"]] == [row["id"] for row in original["results"]]


def test_root_browse_does_not_also_scan_ids_separately(service, search_sql):
    for mode in ("keyword", "semantic", "hybrid"):
        for sort in ("name", "relevance", "duration"):
            search_sql.clear()
            result = service.search(mode=mode, sort=sort)
            assert result["total"] == 3
            assert not any(sql.startswith("SELECT a.id FROM audio_files a") for sql in search_sql)

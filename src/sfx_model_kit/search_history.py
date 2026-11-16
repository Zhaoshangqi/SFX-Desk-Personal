from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
import time
import uuid
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .organization import search_options
from .search_timing import detail, observed_lock


_APPLICATION_ID = 0x53464831
_VERSION = 1
_SQLITE_TIMEOUT = 0.05
_RETRY_BUDGET = 3.0
_MAX_ATTEMPTS = 32
_MAX_OUTSTANDING = 256
_MAX_COMMITTED = 256
_MAX_EVENT_BYTES = 64 * 1024
_SCHEMA = (
    "CREATE TABLE metadata (singleton INTEGER PRIMARY KEY CHECK(singleton=1), high_water TEXT NOT NULL)",
    "CREATE TABLE events (receipt_id TEXT PRIMARY KEY, options_json TEXT NOT NULL, "
    "signature TEXT NOT NULL, used_at TEXT NOT NULL, "
    "state TEXT NOT NULL CHECK(state IN ('pending','committed','failed')), error TEXT)",
)


class HistoryQueueFull(RuntimeError):
    pass


class HistoryUnavailable(RuntimeError):
    pass


class HistoryClosed(HistoryUnavailable):
    pass


def _utc_now():
    return datetime.now(timezone.utc)


def _timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("History timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _receipt_id(value):
    if not isinstance(value, str):
        raise ValueError("receipt_id must be a canonical UUID string")
    try:
        normalized = str(uuid.UUID(value))
    except (ValueError, AttributeError) as error:
        raise ValueError("receipt_id must be a canonical UUID string") from error
    if normalized != value.lower():
        raise ValueError("receipt_id must be a canonical UUID string")
    return normalized


def _receipt_ids(values):
    if values is None:
        return None
    if not isinstance(values, list) or len(values) > 512:
        raise ValueError("receipt_ids must be a list of at most 512 UUIDs")
    return list(dict.fromkeys(_receipt_id(value) for value in values))


def _timeout(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("timeout must be a finite nonnegative number")
    return float(value)


def _serialize(options):
    serialized = json.dumps(search_options(options), ensure_ascii=False, sort_keys=True, allow_nan=False)
    return serialized, hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _check_size(event):
    if len(json.dumps(event, ensure_ascii=False, sort_keys=True).encode("utf-8")) > _MAX_EVENT_BYTES:
        raise ValueError("History event exceeds the 64 KiB size limit")


def _receipt(event, receipt_id=None):
    if event is None:
        return {"receiptId": receipt_id, "state": "unknown", "durable": False, "usedAt": None, "error": None}
    return {"receiptId": event["receipt_id"], "state": event["state"], "durable": True,
            "usedAt": event["used_at"], "error": event["error"]}


class SearchHistory:
    """Keep 256 outstanding events and 256 terminal receipts in the journal.

    Projection prunes normalized options history to 200, never raw query history.
    """

    def __init__(self, database, journal_path):
        self.database = Path(database).resolve()
        self.journal_path = Path(journal_path).resolve()
        self._condition = threading.Condition()
        self._journal_lock = threading.RLock()
        self._stop = threading.Event()
        self._admission_closed = False
        self._admissions = 0
        self._in_flight = False
        self._thread = None
        self._running = False
        self._diagnostic = None
        self._counts = {"pending": 0, "failed": 0, "committed": 0}
        self._counts_known = False
        try:
            if self.database == self.journal_path or (
                self.journal_path.exists() and self.database.samefile(self.journal_path)
            ):
                raise HistoryUnavailable("History journal must be separate from the primary database")
            with closing(self._primary_connection(readonly=True)) as connection:
                timestamps = connection.execute(
                    "SELECT max(used_at) FROM search_history UNION ALL SELECT max(used_at) FROM user_search_history"
                ).fetchall()
                self._main_high_water = max(
                    [_timestamp(row[0]) for row in timestamps if row[0]]
                    + [datetime(1970, 1, 1, tzinfo=timezone.utc)]
                )
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            self._initialize()
        except (sqlite3.Error, OSError, ValueError) as error:
            raise HistoryUnavailable(f"Cannot open search history: {error}") from error
        self._start_projector()

    def _primary_connection(self, readonly=False):
        return sqlite3.connect(
            self.database.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
            uri=True, timeout=_SQLITE_TIMEOUT,
        )

    def _initialize(self):
        with ExitStack() as stack:
            if self.journal_path.exists() and self.journal_path.stat().st_size:
                probe = stack.enter_context(closing(sqlite3.connect(self.journal_path.as_uri() + "?mode=ro", uri=True, timeout=_SQLITE_TIMEOUT)))
                probe.row_factory = sqlite3.Row
                if (probe.execute("PRAGMA user_version").fetchone()[0]
                        or probe.execute("PRAGMA application_id").fetchone()[0]
                        or probe.execute("SELECT 1 FROM sqlite_schema").fetchone()):
                    self._validate_identity(probe)
                    self._validate_contents(probe)
                    self._refresh_counts(probe)
                    return
            connection = stack.enter_context(closing(sqlite3.connect(self.journal_path, timeout=_SQLITE_TIMEOUT)))
            with connection:
                if (connection.execute("PRAGMA user_version").fetchone()[0]
                        or connection.execute("PRAGMA application_id").fetchone()[0]
                        or connection.execute("SELECT 1 FROM sqlite_schema").fetchone()):
                    raise HistoryUnavailable("Search history journal changed during initialization")
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("BEGIN IMMEDIATE")
                for statement in _SCHEMA:
                    connection.execute(statement)
                connection.execute("INSERT INTO metadata VALUES(1,?)", (self._main_high_water.isoformat(timespec="microseconds"),))
                connection.execute(f"PRAGMA application_id={_APPLICATION_ID}")
                connection.execute(f"PRAGMA user_version={_VERSION}")
            self._validate_identity(connection)
            self._refresh_counts(connection)

    def _validate_identity(self, connection):
        if (connection.execute("PRAGMA user_version").fetchone()[0] != _VERSION
                or connection.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID
                or connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal"):
            raise HistoryUnavailable("Unsupported or invalid search history journal identity/durability mode")
        statements = {row[0] for row in connection.execute("SELECT sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'")}
        if statements != set(_SCHEMA):
            raise HistoryUnavailable("Invalid search history journal schema")

    def _validate_contents(self, connection):
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise HistoryUnavailable("Invalid search history journal integrity")
        metadata = connection.execute("SELECT * FROM metadata").fetchall()
        if len(metadata) != 1 or metadata[0]["singleton"] != 1:
            raise HistoryUnavailable("Invalid search history journal metadata")
        high_water = _timestamp(metadata[0]["high_water"])
        events = connection.execute("SELECT * FROM events").fetchall()
        committed = sum(event["state"] == "committed" for event in events)
        if committed > _MAX_COMMITTED or len(events) - committed > _MAX_OUTSTANDING:
            raise HistoryUnavailable("Invalid search history journal capacity")
        for event in events:
            serialized, signature = _serialize(json.loads(event["options_json"]))
            if (serialized != event["options_json"] or signature != event["signature"]
                    or _receipt_id(event["receipt_id"]) != event["receipt_id"]
                    or event["state"] not in ("pending", "failed", "committed")
                    or _timestamp(event["used_at"]) > high_water
                    or event["used_at"] != _timestamp(event["used_at"]).isoformat(timespec="microseconds")
                    or (event["state"] == "failed" and not isinstance(event["error"], str))
                    or (event["state"] != "failed" and event["error"] is not None)):
                raise HistoryUnavailable("Invalid search history journal event")
            _check_size({key: event[key] for key in event.keys() if key not in ("state", "error")})

    @contextmanager
    def _journal_connection(self, write):
        with closing(sqlite3.connect(self.journal_path.as_uri() + "?mode=ro", uri=True, timeout=_SQLITE_TIMEOUT)) as probe:
            probe.row_factory = sqlite3.Row
            self._validate_identity(probe)
            if not write:
                yield probe
                return
            with closing(sqlite3.connect(self.journal_path.as_uri() + "?mode=rw", uri=True, timeout=_SQLITE_TIMEOUT)) as connection:
                connection.row_factory = sqlite3.Row
                self._validate_identity(connection)
                connection.execute("PRAGMA synchronous=FULL")
                yield connection

    def _refresh_counts(self, connection):
        counts = {"pending": 0, "failed": 0, "committed": 0}
        counts.update(dict(connection.execute("SELECT state,count(*) FROM events GROUP BY state")))
        with self._condition:
            self._counts = counts
            self._counts_known = True
            self._condition.notify_all()
        return counts

    @contextmanager
    def _journal(self, write=False):
        with observed_lock(self._journal_lock, 'history_lock_wait'):
            try:
                with detail('history_sqlite_write' if write else 'history_sqlite_read'), self._journal_connection(write) as connection:
                    with connection:
                        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                        self._validate_identity(connection)
                        yield connection
                    self._refresh_counts(connection)
            except (sqlite3.Error, OSError, HistoryUnavailable) as error:
                with self._condition:
                    self._counts_known = False
                    self._diagnostic = f"Search history journal unavailable: {error}"[:1000]
                    self._condition.notify_all()
                raise HistoryUnavailable(self._diagnostic) from error

    @contextmanager
    def _admit(self):
        with observed_lock(self._condition, 'history_condition_wait'):
            if self._admission_closed:
                raise HistoryClosed("Search history admission is closed")
            self._admissions += 1
        try:
            yield
        finally:
            with self._condition:
                self._admissions -= 1
                self._condition.notify_all()

    def enqueue(self, options, receipt_id=None):
        with self._admit():
            serialized, signature = _serialize(options)
            receipt_id = str(uuid.uuid4()) if receipt_id is None else _receipt_id(receipt_id)
            with self._journal(write=True) as connection:
                existing = connection.execute("SELECT * FROM events WHERE receipt_id=?", (receipt_id,)).fetchone()
                if existing is not None:
                    if existing["options_json"] != serialized:
                        raise ValueError("Conflicting receipt_id content")
                    accepted = _receipt(existing)
                else:
                    outstanding = connection.execute("SELECT count(*) FROM events WHERE state!='committed'").fetchone()[0]
                    if outstanding >= _MAX_OUTSTANDING:
                        raise HistoryQueueFull("Search history has 256 outstanding events; retry failed work first")
                    high_water = _timestamp(connection.execute("SELECT high_water FROM metadata WHERE singleton=1").fetchone()[0])
                    try:
                        used_at = max(_utc_now(), max(high_water, self._main_high_water) + timedelta(microseconds=1)).isoformat(timespec="microseconds")
                    except OverflowError as error:
                        raise HistoryUnavailable("Search history timestamp exhausted") from error
                    event = {"receipt_id": receipt_id, "options_json": serialized, "signature": signature, "used_at": used_at}
                    _check_size(event)
                    connection.execute("INSERT INTO events VALUES(?,?,?,?,'pending',NULL)", (receipt_id, serialized, signature, used_at))
                    connection.execute("UPDATE metadata SET high_water=? WHERE singleton=1", (used_at,))
                    accepted = _receipt({**event, "state": "pending", "error": None})
            self._start_projector()
            return accepted

    def status(self, receipt_ids=None):
        selected = _receipt_ids(receipt_ids)
        with self._journal() as connection:
            counts = {"pending": 0, "failed": 0, "committed": 0}
            counts.update(dict(connection.execute("SELECT state,count(*) FROM events GROUP BY state")))
            if selected is None:
                receipts = [_receipt(event) for event in connection.execute(
                    "SELECT * FROM events WHERE state!='committed' ORDER BY used_at DESC,receipt_id ASC LIMIT ?",
                    (_MAX_OUTSTANDING,),
                )]
            elif selected:
                placeholders = ",".join("?" for receipt_id in selected)
                events = {event["receipt_id"]: event for event in connection.execute(
                    f"SELECT * FROM events WHERE receipt_id IN ({placeholders})", selected,
                )}
                receipts = [_receipt(events.get(receipt_id), receipt_id) for receipt_id in selected]
            else:
                receipts = []
        with self._condition:
            return {"version": _VERSION, **counts, "admissionClosed": self._admission_closed,
                    "projectorRunning": self._running, "diagnostic": self._diagnostic, "receipts": receipts}

    def receipt(self, receipt_id):
        return self.status([_receipt_id(receipt_id)])["receipts"][0]

    def recent(self, limit=30):
        if type(limit) is not int or not 0 <= limit <= 30:
            raise ValueError("recent limit must be an integer between 0 and 30")
        with self._journal() as connection:
            events = connection.execute("SELECT * FROM events WHERE state!='committed' ORDER BY used_at DESC,receipt_id ASC").fetchall()
        latest = {}
        for event in events:
            if event["signature"] not in latest:
                latest[event["signature"]] = {"options": json.loads(event["options_json"]),
                                             "signature": event["signature"], **_receipt(event)}
        return list(latest.values())[:limit]

    def retry(self, receipt_ids=None):
        selected = _receipt_ids(receipt_ids)
        with self._admit():
            with self._journal(write=True) as connection:
                if selected is None:
                    connection.execute("UPDATE events SET state='pending',error=NULL WHERE state='failed'")
                elif selected:
                    placeholders = ",".join("?" for receipt_id in selected)
                    connection.execute(f"UPDATE events SET state='pending',error=NULL WHERE state='failed' AND receipt_id IN ({placeholders})", selected)
            with self._condition:
                self._diagnostic = None
            self._start_projector()
        return self.status(selected)

    def _start_projector(self):
        with self._condition:
            if self._running or self._stop.is_set() or (self._counts_known and not self._counts["pending"]):
                return
            self._thread = threading.Thread(target=self._run, name="search-history-projector", daemon=True)
            self._running = True
            try:
                self._thread.start()
            except RuntimeError as error:
                self._thread = None
                self._running = False
                self._diagnostic = f"Cannot start history projector: {error}"[:1000]
                self._condition.notify_all()

    @detail('history_primary_write')
    def _project(self, event):
        options = json.loads(event["options_json"])
        with closing(self._primary_connection()) as connection:
            connection.execute("PRAGMA synchronous=FULL")
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                if options["query"]:
                    connection.execute(
                        "INSERT INTO search_history(query,mode,used_at) VALUES(?,?,?) "
                        "ON CONFLICT(query,mode) DO UPDATE SET used_at=excluded.used_at "
                        "WHERE excluded.used_at>search_history.used_at",
                        (options["query"], options["mode"], event["used_at"]),
                    )
                connection.execute(
                    "INSERT INTO user_search_history(signature,options_json,used_at) VALUES(?,?,?) "
                    "ON CONFLICT(signature) DO UPDATE SET options_json=excluded.options_json,used_at=excluded.used_at "
                    "WHERE excluded.used_at>user_search_history.used_at",
                    (event["signature"], event["options_json"], event["used_at"]),
                )
                connection.execute(
                    "DELETE FROM user_search_history WHERE signature NOT IN "
                    "(SELECT signature FROM user_search_history ORDER BY used_at DESC,signature ASC LIMIT 200)"
                )

    def _acknowledge(self, event):
        with self._journal(write=True) as connection:
            connection.execute("UPDATE events SET state='committed',error=NULL WHERE receipt_id=?", (event["receipt_id"],))
            connection.execute(
                "DELETE FROM events WHERE state='committed' AND receipt_id NOT IN "
                "(SELECT receipt_id FROM events WHERE state='committed' ORDER BY used_at DESC,receipt_id ASC LIMIT ?)",
                (_MAX_COMMITTED,),
            )
        with self._condition:
            self._diagnostic = None

    def _fail(self, event, error):
        message = f"{type(error).__name__}: {error}"[:1000]
        with self._journal(write=True) as connection:
            connection.execute("UPDATE events SET state='failed',error=? WHERE receipt_id=? AND state='pending'", (message, event["receipt_id"]))

    def _deliver(self, event):
        deadline = time.monotonic() + _RETRY_BUDGET
        for attempt in range(_MAX_ATTEMPTS):
            if self._stop.is_set():
                return
            try:
                self._project(event)
            except Exception as error:
                busy = isinstance(error, sqlite3.OperationalError) and getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                remaining = deadline - time.monotonic()
                if busy and attempt + 1 < _MAX_ATTEMPTS and remaining > _SQLITE_TIMEOUT:
                    self._stop.wait(min(0.01 * 2 ** attempt, 0.1, remaining - _SQLITE_TIMEOUT))
                    continue
                if not self._stop.is_set():
                    self._fail(event, error)
                return
            self._acknowledge(event)
            return

    def _run(self):
        try:
            while True:
                with self._condition:
                    if self._stop.is_set() or (self._counts_known and not self._counts["pending"]):
                        self._running = False
                        self._in_flight = False
                        self._condition.notify_all()
                        return
                    self._in_flight = True
                with self._journal() as connection:
                    row = connection.execute("SELECT * FROM events WHERE state='pending' ORDER BY used_at ASC,receipt_id ASC LIMIT 1").fetchone()
                if row is None:
                    continue
                self._deliver(dict(row))
                with self._condition:
                    self._in_flight = False
                    self._condition.notify_all()
        except Exception as error:
            with self._condition:
                self._diagnostic = f"History projector deferred: {error}"[:1000]
        finally:
            with self._condition:
                if self._thread is threading.current_thread():
                    self._running = False
                    self._in_flight = False
                self._condition.notify_all()

    @detail('history_wait')
    def _wait(self, deadline):
        with self._condition:
            while self._admissions or self._running:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
            worker = self._thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(max(0, deadline - time.monotonic()))
        with self._condition:
            counts = self._counts if self._counts_known else dict.fromkeys(self._counts)
            deferred = self._counts["pending"] + self._counts["failed"] if self._counts_known else None
            in_flight = bool(self._admissions or self._in_flight)
            drained = self._counts_known and not deferred and not in_flight
            return {"drained": drained, "durable_deferred": deferred, "in_flight": in_flight,
                    **counts, "countsKnown": self._counts_known, "inFlight": in_flight, "admissionClosed": self._admission_closed,
                    "projectorStopped": self._thread is None or not self._thread.is_alive(),
                    "outcome": "drained" if drained else "in_flight" if in_flight else "durable_deferred" if self._counts_known else "unverified"}

    def flush(self, timeout=2.0):
        deadline = time.monotonic() + _timeout(timeout)
        self._start_projector()
        return self._wait(deadline)

    def close(self, timeout=2.0):
        deadline = time.monotonic() + _timeout(timeout)
        with self._condition:
            self._admission_closed = True
        self._wait(deadline)
        self._stop.set()
        return self._wait(time.monotonic())

from __future__ import annotations

import hashlib
import hmac
import json
import math
import sqlite3
import struct
import threading
import time
import uuid
from contextlib import closing, contextmanager, nullcontext
from itertools import islice
from pathlib import Path

import numpy as np

from .desktop_store import now
from .keyword_refinement import REFINEMENT_POLICY
from .organization import search_options, text
from .request_context import checkpoint, commit_action
from .search_sessions import ROW_TYPE
from .search_identity import IdentityCache


MAX_NODES = 32
MAX_ROWS = 2_000_000
MAX_BYTES = 128 * 1024 * 1024
CHUNK_ROWS = 4096
IDENTITY_BATCH = 500
APPLICATION_ID = 0x53465452
IDENTITY_VERSION = 2
IDENTITY_HEADER = struct.Struct("<qqqII")
IDENTITY_PREFIX = b"sfx-member-v2\0"
CATALOG_READ_TIMEOUT = 30.0
CATALOG_BUSY_SLICE = 0.05
UNSET = object()


class SearchTreeError(ValueError):
    pass


class SearchTreeCapacity(SearchTreeError):
    pass


def identifier(value):
    if not isinstance(value, str):
        raise ValueError("搜索树标识必须是 UUID 字符串")
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError
    except (ValueError, AttributeError) as error:
        raise ValueError("搜索树标识无效") from error
    return value


def encode(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError) as error:
        raise SearchTreeError("搜索树 JSON 数据无效") from error


def decode(value):
    def pairs(entries):
        output = {}
        for key, item in entries:
            if key in output:
                raise ValueError("duplicate key")
            output[key] = item
        return output

    def constant(value):
        raise ValueError("nonfinite value")

    try:
        result = json.loads(value, object_pairs_hook=pairs, parse_constant=constant)
        encode(result)
        return result
    except (ValueError, TypeError, UnicodeError, RecursionError) as error:
        raise SearchTreeError("搜索树 JSON 数据损坏；未扩大搜索范围") from error


@contextmanager
def catalog_read(database):
    checkpoint()
    deadline = time.monotonic() + CATALOG_READ_TIMEOUT
    try:
        with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True, timeout=CATALOG_BUSY_SLICE)) as connection:
            connection.execute("PRAGMA query_only=ON")
            connection.row_factory = sqlite3.Row
            while True:
                checkpoint()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SearchTreeError("素材目录繁忙，建立只读快照超时；未扩大搜索范围，请重试")
                milliseconds = max(1, math.ceil(min(CATALOG_BUSY_SLICE, remaining) * 1000))
                connection.execute(f"PRAGMA busy_timeout={milliseconds}")
                try:
                    connection.execute("BEGIN")
                    connection.execute("SELECT rootpage FROM sqlite_schema LIMIT 1").fetchall()
                except sqlite3.OperationalError as error:
                    if connection.in_transaction:
                        connection.rollback()
                    checkpoint()
                    code = getattr(error, "sqlite_errorcode", None)
                    busy = (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) if code is not None else str(error) in ("database is locked", "database table is locked")
                    if not busy:
                        raise
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise SearchTreeError("素材目录繁忙，建立只读快照超时；未扩大搜索范围，请重试") from error
                    time.sleep(min(0.005, remaining))
                    continue
                checkpoint()
                break
            yield connection
    except (sqlite3.Error, OSError) as error:
        raise SearchTreeError(f"搜索树存储或素材读取失败：{error}；未扩大搜索范围") from error


def signature_chunks(connection, file_ids):
    iterator = iter(file_ids)
    while selected := list(islice(iterator, IDENTITY_BATCH)):
        checkpoint()
        selected = [int(file_id) for file_id in selected]
        rows = connection.execute(
            "SELECT id,library_id,path,size_bytes,modified_ns FROM audio_files WHERE id IN ("
            + ",".join("?" for _ in selected) + ")", selected)
        signatures = {row[0]: member_signature(row) for row in rows}
        if any(file_id not in signatures for file_id in selected):
            raise SearchTreeError("搜索结果素材已删除或索引身份已变化；未扩大搜索范围")
        yield b"".join(signatures[file_id] for file_id in selected)


def member_signature(row):
    file_id, library, path, size, modified = row
    if type(file_id) is not int or type(size) is not int or type(modified) is not int or file_id <= 0 or size < 0:
        raise SearchTreeError("素材身份整数类型无效；未扩大搜索范围")
    if not isinstance(library, str) or not isinstance(path, str) or not library or not path:
        raise SearchTreeError("素材身份路径或素材库无效；未扩大搜索范围")
    try:
        library_bytes, path_bytes = library.encode("utf-8"), path.encode("utf-8")
        header = IDENTITY_HEADER.pack(file_id, size, modified, len(library_bytes), len(path_bytes))
        return hashlib.sha256(IDENTITY_PREFIX + header + library_bytes + path_bytes).digest()
    except (UnicodeError, struct.error, OverflowError) as error:
        raise SearchTreeError("素材身份编码无效；未扩大搜索范围") from error


def capture_signatures(connection, file_ids):
    return b"".join(signature_chunks(connection, file_ids))


def validate_members(connection, snapshot, offset=0, limit=None, identity_cache=None):
    if snapshot.member_signatures is None:
        raise SearchTreeError("快照没有原搜索身份约束，不能保存或恢复")
    ending = len(snapshot.rows) if limit is None else min(len(snapshot.rows), offset + limit)
    expected = memoryview(snapshot.member_signatures)
    position = offset * 32
    selected = snapshot.rows["id"][offset:ending]
    chunks = signature_chunks(connection, selected) if identity_cache is None else (identity_cache.capture(connection, selected),)
    for observed in chunks:
        if not hmac.compare_digest(observed, expected[position:position + len(observed)]):
            raise SearchTreeError("搜索结果素材身份已变化或 ID 已重绑；未扩大搜索范围")
        position += len(observed)


class SearchTree:
    def __init__(self, database, path, *, max_nodes=MAX_NODES, max_rows=MAX_ROWS, max_bytes=MAX_BYTES, identity_cache=None):
        self.database = Path(database).resolve()
        self.path = Path(path).resolve()
        if self.path == self.database or (self.path.exists() and self.database.exists() and self.path.samefile(self.database)):
            raise ValueError("搜索树存储不能覆盖素材目录数据库")
        self.max_nodes, self.max_rows, self.max_bytes = max_nodes, max_rows, max_bytes
        self.identity_cache = identity_cache
        self.lock = threading.RLock()
        self.initialization_lock = threading.RLock()
        self._initialized = False

    def _connect(self, *, create=False, readonly=False):
        mode = "rwc" if create else "ro" if readonly else "rw"
        connection = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=0.25)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        if not readonly:
            connection.execute("PRAGMA synchronous=FULL")
        return connection

    def _ensure(self):
        if self._initialized:
            return
        if self.path.exists():
            with closing(self._connect(readonly=True)) as connection:
                self._schema(connection)
                if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise SearchTreeError("搜索树数据库损坏")
            with closing(self._connect()) as connection:
                if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                    raise SearchTreeError("搜索树无法启用并发读取日志；未重建数据库")
        else:
            with closing(self._connect(create=True)) as connection:
                if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                    raise SearchTreeError("搜索树无法启用并发读取日志；未重建数据库")
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY,parent_id TEXT REFERENCES nodes(id) ON DELETE CASCADE,"
                                   "row_count INTEGER NOT NULL CHECK(row_count>=0),immutable_json TEXT NOT NULL,view_json TEXT NOT NULL,checksum BLOB NOT NULL)")
                connection.execute("CREATE TABLE chunks (node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,ordinal INTEGER NOT NULL,"
                                   "rows BLOB NOT NULL,signatures BLOB NOT NULL,checksum BLOB NOT NULL,PRIMARY KEY(node_id,ordinal)) WITHOUT ROWID")
                connection.execute("CREATE TABLE receipts (node_id TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,session_id TEXT NOT NULL,"
                                   "PRIMARY KEY(node_id,session_id)) WITHOUT ROWID")
                connection.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1),active_id TEXT REFERENCES nodes(id) ON DELETE SET NULL)")
                connection.execute("INSERT INTO state VALUES(1,NULL)")
                connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
                connection.execute("PRAGMA user_version=1")
                connection.commit()
        self._initialized = True

    def _schema(self, connection):
        if (connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
                or connection.execute("PRAGMA user_version").fetchone()[0] != 1):
            raise SearchTreeError("搜索树存储格式损坏或版本不支持；未重建数据库")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise SearchTreeError("搜索树父节点或数据块引用损坏")

    @contextmanager
    def _lock(self, lock=None):
        lock = self.lock if lock is None else lock
        while not lock.acquire(timeout=0.05):
            checkpoint()
        try:
            checkpoint()
            yield
        finally:
            lock.release()

    @contextmanager
    def _transaction(self, *, write=False):
        checkpoint()
        try:
            with self._lock(self.initialization_lock):
                self._ensure()
            with self._lock() if write else nullcontext():
                with closing(self._connect(readonly=not write)) as connection:
                    connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    try:
                        self._schema(connection)
                        self._budget(connection, hard=True)
                        yield connection
                    finally:
                        if connection.in_transaction:
                            connection.rollback()
        except (sqlite3.Error, OSError) as error:
            raise SearchTreeError(f"搜索树存储失败：{error}；未扩大搜索范围，可重试保存") from error

    def _budget(self, connection, *, hard=False):
        count, rows, size = connection.execute(
            "SELECT count(*),coalesce(sum(row_count),0),coalesce(sum(length(CAST(id AS BLOB))+"
            "length(CAST(coalesce(parent_id,'') AS BLOB))+length(CAST(immutable_json AS BLOB))+"
            "length(CAST(view_json AS BLOB))+length(checksum)+8),0) FROM nodes").fetchone()
        size += connection.execute("SELECT coalesce(sum(length(rows)+length(signatures)+length(checksum)+length(CAST(node_id AS BLOB))+8),0) FROM chunks").fetchone()[0]
        size += connection.execute("SELECT coalesce(sum(length(CAST(node_id AS BLOB))+length(CAST(session_id AS BLOB))),0) FROM receipts").fetchone()[0]
        state = connection.execute("SELECT coalesce(length(CAST(active_id AS BLOB)),0)+8 FROM state WHERE id=1").fetchone()
        if state is None:
            raise SearchTreeError("搜索树活动状态缺失，存储损坏")
        size += state[0]
        self._check_budget(count, rows, size, hard=hard)
        return count, rows, size

    def _check_budget(self, count, rows, size, *, hard=False):
        limits = (MAX_NODES, MAX_ROWS, MAX_BYTES) if hard else (self.max_nodes, self.max_rows, self.max_bytes)
        if count > limits[0] or rows > limits[1] or size > limits[2]:
            raise SearchTreeCapacity("搜索树容量已满（节点、总行数或包含签名/JSON的字节预算）；未驱逐任何节点")

    def _reserve_snapshot(self, connection, node_id, session_id, parent_id, snapshot, serialized, view):
        count, rows, size = self._budget(connection)
        chunk_count = (len(snapshot.rows) + CHUNK_ROWS - 1) // CHUNK_ROWS
        added = (len(node_id.encode("utf-8")) + len((parent_id or "").encode("utf-8"))
                 + len(serialized.encode("utf-8")) + len(encode(view)) + 32 + 8
                 + snapshot.rows.nbytes + len(snapshot.member_signatures)
                 + chunk_count * (32 + len(node_id.encode("utf-8")) + 8)
                 + len(node_id.encode("utf-8")) + len(session_id.encode("utf-8")))
        self._check_budget(count + 1, rows + len(snapshot.rows), size + added)

    @staticmethod
    def _commit(connection):
        checkpoint()
        try:
            commit_action(connection.commit)
        except sqlite3.Error as error:
            raise SearchTreeError(f"搜索树存储提交失败：{error}；可重试保存") from error

    def _headers(self, connection):
        headers = {}
        for row in connection.execute("SELECT * FROM nodes ORDER BY rowid"):
            identifier(row["id"])
            immutable, view = decode(row["immutable_json"]), decode(row["view_json"])
            if (not isinstance(immutable, dict) or set(immutable) != {"version", "identityVersion", "binding", "parentBinding", "options", "metadata"}
                    or type(immutable["version"]) is not int or immutable["version"] != 1
                    or type(immutable["identityVersion"]) is not int or immutable["identityVersion"] != IDENTITY_VERSION):
                raise SearchTreeError("搜索树快照格式损坏")
            if type(row["checksum"]) is not bytes or len(row["checksum"]) != 32:
                raise SearchTreeError("搜索树快照校验字段损坏")
            identifier(immutable["binding"])
            if not isinstance(immutable["metadata"], dict):
                raise SearchTreeError("搜索树执行条件或诊断数据损坏")
            refinement = immutable["metadata"].get("refinement")
            keyword_refinement = (immutable["parentBinding"] is not None and isinstance(immutable["options"], dict)
                                  and immutable["options"].get("mode") == "keyword" and isinstance(refinement, dict)
                                  and refinement.get("policy") == REFINEMENT_POLICY)
            if search_options(immutable["options"], keyword_refinement=keyword_refinement) != immutable["options"]:
                raise SearchTreeError("搜索树执行条件或诊断数据损坏")
            if type(row["row_count"]) is not int or not 0 <= row["row_count"] <= MAX_ROWS:
                raise SearchTreeError("搜索树行数损坏")
            self._validate_view(view, row["row_count"])
            headers[row["id"]] = {"row": row, "immutable": immutable, "view": view}
        for node_id, header in headers.items():
            parent_id = header["row"]["parent_id"]
            binding = header["immutable"]["parentBinding"]
            if parent_id is None:
                if binding is not None:
                    raise SearchTreeError("搜索树父范围绑定损坏")
            elif (parent_id not in headers or not isinstance(binding, list) or len(binding) != 2
                  or binding[0] != headers[parent_id]["immutable"]["binding"] or binding[1] not in (None, parent_id)):
                raise SearchTreeError("搜索树父范围绑定损坏")
            ancestors = {node_id}
            while parent_id is not None:
                if parent_id in ancestors or parent_id not in headers:
                    raise SearchTreeError("搜索树祖先缺失或循环")
                ancestors.add(parent_id)
                parent_id = headers[parent_id]["row"]["parent_id"]
        active = connection.execute("SELECT active_id FROM state WHERE id=1").fetchone()
        if active is None or active[0] is not None and active[0] not in headers:
            raise SearchTreeError("搜索树活动节点损坏")
        return headers

    @staticmethod
    def _validate_view(view, total):
        if not isinstance(view, dict) or set(view) != {"title", "collapsed", "offset", "selectedId", "scrollTop", "createdAt", "updatedAt"}:
            raise SearchTreeError("搜索树视图格式损坏")
        text(view["title"], "节点名称", 120)
        if type(view["collapsed"]) is not bool or type(view["offset"]) is not int or not 0 <= view["offset"] <= total:
            raise ValueError("搜索树折叠或分页状态无效")
        if view["selectedId"] is not None and (type(view["selectedId"]) is not int or not 0 < view["selectedId"] < 2**63):
            raise ValueError("搜索树选中素材无效")
        if type(view["scrollTop"]) not in (int, float) or not math.isfinite(view["scrollTop"]) or not 0 <= view["scrollTop"] <= 10**12:
            raise ValueError("搜索树滚动位置无效")
        for field in ("createdAt", "updatedAt"):
            text(view[field], "节点时间", 64)

    @staticmethod
    def _public(header):
        return {"id": header["row"]["id"], "parentId": header["row"]["parent_id"], "total": header["row"]["row_count"],
                "options": header["immutable"]["options"], **header["view"]}

    def list(self):
        with self._transaction() as connection:
            headers = self._headers(connection)
            return {"version": 1, "nodes": [self._public(header) for header in headers.values()],
                    "activeId": connection.execute("SELECT active_id FROM state WHERE id=1").fetchone()[0],
                    "limits": {"maxNodes": self.max_nodes, "maxRows": self.max_rows, "maxBytes": self.max_bytes}}

    def _verified_chunks(self, connection, header):
        row, immutable = header["row"], header["immutable"]
        checksum = hashlib.sha256(encode([row["id"], row["parent_id"], row["row_count"], immutable]))
        position = 0
        ordinal = 0
        for chunk in connection.execute("SELECT * FROM chunks WHERE node_id=? ORDER BY ordinal", (row["id"],)):
            checkpoint()
            raw, identity = chunk["rows"], chunk["signatures"]
            if (type(raw) is not bytes or type(identity) is not bytes or chunk["ordinal"] != ordinal
                    or not 0 < len(raw) <= CHUNK_ROWS * ROW_TYPE.itemsize or len(raw) % ROW_TYPE.itemsize
                    or len(identity) != len(raw) or type(chunk["checksum"]) is not bytes or len(chunk["checksum"]) != 32):
                raise SearchTreeError("搜索树结果数据块损坏")
            digest = hashlib.sha256(raw + identity).digest()
            if not hmac.compare_digest(digest, chunk["checksum"]):
                raise SearchTreeError("搜索树结果校验失败，数据损坏")
            checksum.update(digest)
            count = len(raw) // ROW_TYPE.itemsize
            if position + count > row["row_count"]:
                raise SearchTreeError("搜索树结果行数损坏")
            yield position, count, raw, identity
            position += count
            ordinal += 1
        if position != row["row_count"] or not hmac.compare_digest(checksum.digest(), row["checksum"]):
            raise SearchTreeError("搜索树结果不完整或校验损坏")

    def _read_snapshot(self, connection, header, sessions):
        row, immutable = header["row"], header["immutable"]
        if row["row_count"] > sessions.max_rows:
            raise SearchTreeCapacity("搜索树结果超过当前内存快照容量")
        rows = np.empty(row["row_count"], dtype=ROW_TYPE)
        signatures = bytearray(row["row_count"] * 32)
        for position, count, raw, identity in self._verified_chunks(connection, header):
            rows[position:position + count] = np.frombuffer(raw, dtype=ROW_TYPE)
            signatures[position * 32:(position + count) * 32] = identity
        if np.any(rows["id"] <= 0) or len(np.unique(rows["id"])) != len(rows):
            raise SearchTreeError("搜索树素材成员无效或重复")
        for field in ("score", "keyword", "semantic"):
            if np.any(np.isinf(rows[field])):
                raise SearchTreeError("搜索树分数无效")
        selected = header["view"]["selectedId"]
        if selected is not None and not np.any(rows["id"] == selected):
            raise SearchTreeError("搜索树选择不在结果范围内")
        binding = immutable["parentBinding"]
        return sessions.prepare_rows(rows, immutable["metadata"], executed_options=immutable["options"],
                                     member_signatures=bytes(signatures), parent_binding=tuple(binding) if binding else None,
                                     binding=immutable["binding"], tree_node_id=row["id"])

    def load(self, node_id, sessions):
        identifier(node_id)
        with self._transaction() as connection:
            header = self._headers(connection).get(node_id)
            if header is None:
                raise SearchTreeError("搜索树节点不存在或已删除；未扩大搜索范围")
            return self._read_snapshot(connection, header, sessions)

    def save(self, node_id, session_id, parent_id, sessions):
        identifier(node_id)
        identifier(session_id)
        if parent_id is not None:
            identifier(parent_id)
        with self._transaction(write=True) as connection:
            headers = self._headers(connection)
            existing = headers.get(node_id)
            if existing is not None and existing["row"]["parent_id"] != parent_id:
                raise ValueError("节点 ID 已属于不同的父范围")
            if existing is not None and connection.execute("SELECT 1 FROM receipts WHERE node_id=? AND session_id=?", (node_id, session_id)).fetchone():
                for chunk in self._verified_chunks(connection, existing):
                    pass
                self._commit(connection)
                return self._public(existing)
            snapshot = sessions.get(session_id)
            if snapshot.executed_options is None or snapshot.member_signatures is None:
                raise SearchTreeError("快照缺少原始执行条件或成员身份，不能保存")
            parent = headers.get(parent_id)
            if snapshot.parent_binding is None:
                if parent_id is not None:
                    raise ValueError("根快照不能伪造父范围")
            elif (parent is None or snapshot.parent_binding[0] != parent["immutable"]["binding"]
                  or snapshot.parent_binding[1] not in (None, parent_id)):
                raise ValueError("保存的父节点与原搜索父范围不匹配")
            immutable = {"version": 1, "identityVersion": IDENTITY_VERSION, "binding": snapshot.binding, "parentBinding": snapshot.parent_binding,
                         "options": snapshot.executed_options, "metadata": snapshot.metadata}
            serialized = encode(immutable).decode("utf-8")
            if existing is not None and serialized != existing["row"]["immutable_json"]:
                raise ValueError("节点 ID 已用于不同的不可变快照")
            with catalog_read(self.database) as catalog:
                validate_members(catalog, snapshot, identity_cache=self.identity_cache)
                if existing is not None:
                    previous = self._read_snapshot(connection, existing, sessions)
                    if previous.rows.tobytes() != snapshot.rows.tobytes() or previous.member_signatures != snapshot.member_signatures:
                        raise ValueError("节点 ID 已用于不同的结果内容")
                else:
                    timestamp = now()
                    view = {"title": snapshot.executed_options["query"][:120].strip() or "搜索结果", "collapsed": False,
                            "offset": 0, "selectedId": None, "scrollTop": 0, "createdAt": timestamp, "updatedAt": timestamp}
                    self._reserve_snapshot(connection, node_id, session_id, parent_id, snapshot, serialized, view)
                    checksum = hashlib.sha256(encode([node_id, parent_id, len(snapshot.rows), immutable]))
                    connection.execute("INSERT INTO nodes VALUES(?,?,?,?,?,?)", (node_id, parent_id, len(snapshot.rows), serialized,
                                                                                 encode(view).decode("utf-8"), b""))
                    for ordinal, start in enumerate(range(0, len(snapshot.rows), CHUNK_ROWS)):
                        checkpoint()
                        raw = snapshot.rows[start:start + CHUNK_ROWS].tobytes()
                        identity = snapshot.member_signatures[start * 32:(start + CHUNK_ROWS) * 32]
                        digest = hashlib.sha256(raw + identity).digest()
                        checksum.update(digest)
                        connection.execute("INSERT INTO chunks VALUES(?,?,?,?,?)", (node_id, ordinal, raw, identity, digest))
                    connection.execute("UPDATE nodes SET checksum=? WHERE id=?", (checksum.digest(), node_id))
                connection.execute("INSERT INTO receipts VALUES(?,?)", (node_id, session_id))
                self._budget(connection)
                result = self._public(self._headers(connection)[node_id])
                self._commit(connection)
                return result

    def update(self, node_id, *, title=UNSET, collapsed=UNSET, offset=UNSET, selected_id=UNSET, scroll_top=UNSET, active=UNSET):
        identifier(node_id)
        if active is not UNSET and type(active) is not bool:
            raise ValueError("搜索树活动状态无效")
        with self._transaction(write=True) as connection:
            header = self._headers(connection).get(node_id)
            if header is None:
                raise ValueError("搜索树节点不存在")
            view = dict(header["view"])
            for field, value in (("title", title), ("collapsed", collapsed), ("offset", offset), ("selectedId", selected_id), ("scrollTop", scroll_top)):
                if value is not UNSET:
                    view[field] = value
            self._validate_view(view, header["row"]["row_count"])
            if selected_id is not UNSET and selected_id is not None:
                found = False
                for chunk in connection.execute("SELECT rows FROM chunks WHERE node_id=? ORDER BY ordinal", (node_id,)):
                    checkpoint()
                    if np.any(np.frombuffer(chunk[0], dtype=ROW_TYPE)["id"] == selected_id):
                        found = True
                if not found:
                    raise ValueError("选中素材不属于此搜索节点")
            view["updatedAt"] = now()
            connection.execute("UPDATE nodes SET view_json=? WHERE id=?", (encode(view).decode("utf-8"), node_id))
            if active is True:
                connection.execute("UPDATE state SET active_id=? WHERE id=1", (node_id,))
            elif active is False:
                connection.execute("UPDATE state SET active_id=NULL WHERE id=1 AND active_id=?", (node_id,))
            self._budget(connection)
            result = self._public({**header, "view": view})
            self._commit(connection)
            return result

    def delete(self, node_id):
        identifier(node_id)
        with self._transaction(write=True) as connection:
            headers = self._headers(connection)
            if node_id not in headers:
                raise ValueError("搜索树节点不存在")
            deleted = [node_id]
            for parent_id in deleted:
                deleted.extend(key for key, header in headers.items() if header["row"]["parent_id"] == parent_id)
            connection.execute("DELETE FROM nodes WHERE id=?", (node_id,))
            active = connection.execute("SELECT active_id FROM state WHERE id=1").fetchone()[0]
            self._commit(connection)
            return {"deletedIds": deleted, "activeId": active}

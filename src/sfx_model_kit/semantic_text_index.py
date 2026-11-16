import hashlib
import json
from pathlib import Path
import sqlite3
from threading import RLock

from .keyword_projection_cache import trusted_schema
from .native_rank import BM25_WEIGHTS, LEXICAL_LIMIT
from .request_context import checkpoint
from .retrieval_projection import FTS_TOKENIZER, RETRIEVAL_FIELDS
from .catalog_search_revision import trusted_search_revision
from .primary_eligibility_store import catalog_binding
from .restart_cache import RestartCache, file_identity
from .search_timing import detail, observed_lock


INDEX_POLICY = "semantic-eleven-field-fts-v1"


def project_record(record):
    raw = json.loads(record["metadata_json"]) if record["metadata_json"] else {}
    if not isinstance(raw, dict):
        raise ValueError("检索元数据必须是对象")
    imported = bool(record["source_id"])
    if imported and raw.get("id") != record["source_id"]:
        raise ValueError("检索元数据来源身份不匹配")
    if imported and "index_status" in raw and "ingest_state" in raw:
        state = raw["ingest_state"]
        if raw["index_status"] in (None, "invalid") or not isinstance(state, (int, float)) or state < 1:
            return None
    fallback = {"file_name": record["file_name"], "sm_description": record["description"],
                "sm_keywords": record["keywords"], "derived_ucs_category": record["ucs_category"],
                "derived_ucs_subcategory": record["ucs_subcategory"]}
    values = []
    for field in RETRIEVAL_FIELDS:
        value = raw.get(field, fallback.get(field)) if imported else fallback.get(field, raw.get(field))
        if value is not None and not isinstance(value, str):
            raise ValueError("检索字段必须是文本或空值: " + field)
        values.append(value or "")
    return tuple(values)


class SemanticTextIndex:
    def __init__(self, database, path, persist_validation=False):
        self.database = Path(database).resolve()
        self.path = Path(path).resolve()
        if self.path == self.database or self.path.parent != self.database.parent:
            raise ValueError("语义文字索引必须保存在自研目录中")
        self._lock = RLock()
        self._connection = None
        self._verified_version = None
        self._synced_snapshot = None
        self._synced_tables = None
        self._closed = False
        self.statistics = {"projectedRows": 0, "syncs": 0}
        self._restart = RestartCache(self.database.parent / 'cache/text-validation-v1.sqlite3', max_bytes=65536, max_entries=2) if persist_validation else None
        self._restart_catalog = None
        self._restart_token = None
        self._published_proof = None

    def _file_proof(self):
        wal = Path(str(self.path) + '-wal')
        identity = file_identity(wal)
        if len(identity) == 2 or identity[3] == 0:
            identity = None
        return [INDEX_POLICY, file_identity(self.path), identity]

    @detail('fts_open')
    def _open(self):
        if self._closed:
            raise ValueError("语义文字索引已经关闭")
        if self._connection is None:
            self._connection = sqlite3.connect(self.path, check_same_thread=False)
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.executescript("""
                CREATE TABLE IF NOT EXISTS binding(policy TEXT NOT NULL,database_path TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS libraries(library_id TEXT PRIMARY KEY,table_name TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS records(file_id INTEGER PRIMARY KEY,library_id TEXT NOT NULL,
                    available INTEGER NOT NULL,source_id TEXT,revision BLOB,indexed INTEGER NOT NULL);
            """)
        return self._connection

    def _verify_binding(self, cache):
        binding = cache.execute("SELECT policy,database_path FROM binding").fetchall()
        expected = (INDEX_POLICY, str(self.database))
        if binding and binding != [expected]:
            raise ValueError("语义文字索引版本或目录身份不匹配")
        if not binding:
            cache.execute("INSERT INTO binding VALUES(?,?)", expected)

    @detail('fts_verify')
    def _verify_cache(self, cache):
        version = cache.execute("PRAGMA data_version").fetchone()[0]
        if version == self._verified_version:
            return
        self._synced_snapshot = None
        tables = dict(cache.execute("SELECT library_id,table_name FROM libraries"))
        if self._verified_version is None and self._restart is not None:
            proof = self._file_proof()
            saved = self._restart.get(proof)
            if saved is not None:
                try:
                    previous = json.loads(saved)
                    if isinstance(previous, dict) and previous.get('verified') == INDEX_POLICY:
                        self._published_proof = (proof, previous.get('catalog'))
                        if self._restart_catalog is not None and previous.get('catalog') == self._restart_catalog:
                            self._synced_snapshot = self._restart_token
                            self._synced_tables = tables
                        self._verified_version = version
                        return
                except (ValueError, TypeError, UnicodeError):
                    pass
        broken = self._verified_version is not None
        for library_id in tables:
            checkpoint()
            table = self._table(cache, library_id, tables)
            expected = cache.execute("SELECT count(*) FROM records WHERE library_id=? AND indexed=1", (library_id,)).fetchone()[0]
            actual = cache.execute("SELECT count(*) FROM " + table).fetchone()[0]
            missing = cache.execute("SELECT 1 FROM " + table + " f LEFT JOIN records r ON r.file_id=f.rowid WHERE r.file_id IS NULL OR r.indexed!=1 OR r.library_id!=? OR f.file_id!=r.file_id LIMIT 1", (library_id,)).fetchone()
            broken |= expected != actual or missing is not None
        if broken:
            for table in tables.values():
                cache.execute("DROP TABLE " + table)
            cache.execute("DELETE FROM records")
            cache.execute("DELETE FROM libraries")
            checkpoint()
        self._verified_version = version

    def _table(self, cache, library_id, tables):
        table = tables.get(library_id)
        if table is None:
            table = "lexical_" + hashlib.sha256(library_id.encode("utf8")).hexdigest()
            cache.execute("CREATE VIRTUAL TABLE " + table + " USING fts5(file_id UNINDEXED," +
                          ",".join(RETRIEVAL_FIELDS) + ",tokenize='" + FTS_TOKENIZER + "')")
            cache.execute("INSERT INTO libraries VALUES(?,?)", (library_id, table))
            tables[library_id] = table
        if table != "lexical_" + hashlib.sha256(library_id.encode("utf8")).hexdigest():
            raise ValueError("语义文字索引表身份无效")
        return table

    @detail('fts_sync')
    def _sync(self, connection, cache):
        if trusted_schema(connection) is None:
            raise ValueError("语义文字索引无法确认目录版本，请重新启动更新后的程序")
        current = {row[0]: tuple(row[1:]) for row in connection.execute(
            "SELECT a.id,a.library_id,a.available,d.source_id,k.revision FROM main.audio_files a "
            "LEFT JOIN main.audio_details d ON d.file_id=a.id "
            "LEFT JOIN main.catalog_keyword_revisions k ON k.file_id=a.id")}
        if any(type(proof[-1]) is not bytes or len(proof[-1]) != 16 for proof in current.values()):
            raise ValueError("语义文字索引的素材修订信息缺失或无效")
        checkpoint()
        previous = {row[0]: tuple(row[1:]) for row in cache.execute(
            "SELECT file_id,library_id,available,source_id,revision,indexed FROM records")}
        tables = dict(cache.execute("SELECT library_id,table_name FROM libraries"))
        changed = [file_id for file_id, proof in current.items() if file_id not in previous or previous[file_id][:-1] != proof]
        deleted = previous.keys() - current.keys()
        if not changed and not deleted:
            return tables
        for file_id in [*deleted, *(file_id for file_id in changed if file_id in previous)]:
            checkpoint()
            old = previous[file_id]
            if old[-1]:
                cache.execute("DELETE FROM " + self._table(cache, old[0], tables) + " WHERE rowid=?", (file_id,))
            cache.execute("DELETE FROM records WHERE file_id=?", (file_id,))
        for start in range(0, len(changed), 500):
            checkpoint()
            group = changed[start:start + 500]
            statement = ("SELECT a.id,a.file_name,d.source_id,d.metadata_json,d.description,d.keywords,"
                         "d.ucs_category,d.ucs_subcategory FROM main.audio_files a "
                         "LEFT JOIN main.audio_details d ON d.file_id=a.id WHERE a.id IN (" + ",".join("?" for _ in group) + ") ORDER BY a.id")
            for record in connection.execute(statement, group):
                checkpoint()
                file_id = record["id"]
                proof = current[file_id]
                values = project_record(record) if proof[1] else None
                self.statistics["projectedRows"] += 1
                if values is not None:
                    table = self._table(cache, proof[0], tables)
                    cache.execute("INSERT INTO " + table + "(rowid,file_id," + ",".join(RETRIEVAL_FIELDS) + ") VALUES(" + ",".join("?" for _ in range(13)) + ")", (file_id, file_id, *values))
                cache.execute("INSERT INTO records VALUES(?,?,?,?,?,?)", (file_id, *proof, int(values is not None)))
        checkpoint()
        self.statistics["syncs"] += 1
        return tables

    def search(self, connection, expression, library_ids=None, *, fast=False):
        checkpoint()
        if not connection.in_transaction:
            raise ValueError("语义文字索引必须使用已固定的目录事务")
        main = next((row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "main"), None)
        if not main or Path(main).resolve() != self.database:
            raise ValueError("语义文字索引不能跨目录使用")
        if not expression:
            return []
        with observed_lock(self._lock, 'fts_lock_wait'):
            cache = self._open()
            previous_version = self._verified_version
            try:
                with detail('fts_sqlite_write'), cache:
                    cache.execute("BEGIN IMMEDIATE")
                    changes = cache.total_changes
                    self._verify_binding(cache)
                    token = trusted_search_revision(connection)
                    self._restart_token = token
                    self._restart_catalog = catalog_binding(self.database, trusted_schema(connection), token) if token is not None else None
                    self._verify_cache(cache)
                    if token is not None and token == self._synced_snapshot:
                        tables = self._synced_tables
                    else:
                        self._synced_snapshot = None
                        tables = self._sync(connection, cache)
                        checkpoint()
                        self._synced_tables = tables
                        self._synced_snapshot = token
                    hits = []
                    for library_id in sorted(tables):
                        if library_ids is not None and library_id not in library_ids:
                            continue
                        checkpoint()
                        table = self._table(cache, library_id, tables)
                        weights = ",".join(str(value) for value in BM25_WEIGHTS)
                        with detail('fts_query'):
                            if fast:
                                hits.extend(cache.execute("SELECT rowid,rank AS score FROM " + table + " WHERE " + table + " MATCH ? AND rank MATCH ? ORDER BY rank LIMIT ?", (expression, "bm25(" + weights + ")", LEXICAL_LIMIT)).fetchall())
                            else:
                                hits.extend(cache.execute("SELECT rowid,bm25(" + table + "," + weights + ") AS score FROM " + table + " WHERE " + table + " MATCH ? ORDER BY score LIMIT ?", (expression, LEXICAL_LIMIT)).fetchall())
                    checkpoint()
                    proof = self._file_proof() if self._restart is not None and cache.total_changes == changes else None
                if proof is not None and (proof, self._restart_catalog) != self._published_proof:
                    with detail('fts_sqlite_write'):
                        self._restart.put(proof, json.dumps({'verified': INDEX_POLICY, 'catalog': self._restart_catalog}).encode('utf8'))
                    self._published_proof = (proof, self._restart_catalog)
            except BaseException:
                self._verified_version = previous_version
                self._synced_snapshot = None
                self._synced_tables = None
                raise
            return hits

    def close(self):
        with self._lock:
            self._closed = True
            if self._connection is not None:
                self._connection.close()
                self._connection = None

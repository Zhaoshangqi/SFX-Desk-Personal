from __future__ import annotations

import copy
from .local_data_path import local_data_path
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

import numpy as np

from .audio import resolve_ffmpeg
from .audio_discovery import VISIBLE_INDEXED_AUDIO
from .desktop_store import DIMENSION, SPACE, connect, digest, import_soundseeker, initialize, rebase_managed_generations, verify_models
from .runtime import ClapRuntime
from .ucs import UCSModels
from .translation import LocalTranslator, contains_chinese, translate_search_text
from .translation_restart import translation_binding
from .restart_cache import RestartCache
from .deferred_cache import DeferredCacheWrites
from .cold_preparation import ColdPreparation
from .model_restart import verify_models_cached
from .identity_restart import IdentityRestart
from .query_terms import prepare_query_terms
from .organization import SIMILARITY_SORTS, Organization, require_filter_libraries, search_options, validate_filters
from .search_sessions import SearchSessions
from .search_tree import IdentityCache, SearchTree, catalog_read, validate_members
from .vector_search import InvalidSimilarity, VectorSearchCache
from .search_personalization import PERSONALIZATION_POLICY, personalize_rankings
from .catalog_status import CatalogStatusCache
from . import startup_catalog
from .search_history import SearchHistory
from .external_reference import AUDIO_MODEL_PATH
from .request_context import RequestCancelled, checkpoint, commit
from .retrieval_policy import apply_result_limit
from .retrieval_policy_accelerated import apply_catalog_retrieval_policy as apply_retrieval_policy
from .fast_retrieval import candidates as fast_candidates
from .keyword_refinement import REFINEMENT_POLICY, PROJECTION_POLICY, compile_keyword_query
from .inline_search_filters import split_inline_filters
from .source_path import read_routes, resolve_source
from .keyword_projection_cache import KeywordProjectionCache
from .semantic_text_index import SemanticTextIndex
from .native_rank import compile_semantic_terms, normalize_bm25
from .native_rank_accelerated import fuse_rankings, fuse_catalog_rankings
from .exact_math import available as exact_translation_math_available
from .primary_eligibility_cache import PrimaryEligibilityCache
from .ucs_labels import translated_categories
from .import_reuse import imported_libraries
from .library_workspaces import LibraryWorkspaces
from .result_facets import search_result_facets
from .similarity_variants import VariantProjectionCache, similarity_variants
from .search_timing import stage as search_stage, trace_search
from .search_timing import detail as search_detail
from .search_priority import SearchPriority
from .ann_preview import AnnPreview
from .scope_cache import DurationScope, ScopeCache
from .search_progress import ProgressRegistry, progressive_search, preview_requested, publish_preview


def fts_query(query: str) -> str:
    if len(query) > 1024:
        raise ValueError("Search query is too long")
    if '"' in query or re.search(r"\b(AND|OR|NOT)\b|\w+:", query):
        return query
    return " AND ".join('"' + word.replace('"', '""') + '"*' for word in query.split()[:32])


@contextmanager
def model_lock(lock):
    while not lock.acquire(timeout=.05):
        checkpoint()
    try:
        checkpoint()
        yield
    finally:
        lock.release()


class DesktopService:
    def __init__(self, data_root: Path, model_root: Path):
        self.data_root = data_root.resolve()
        self.database = self.data_root / "app.sqlite3"
        self.model_root = model_root.resolve()
        if not local_data_path(self.data_root):
            raise ValueError("Personal data requires an absolute local directory")
        initialize(self.database)
        rebase_managed_generations(self.database, data_root)
        from .library_removal import retry_cleanup
        retry_cleanup(self.database, self.data_root)
        self.runtime = None
        self.ucs = None
        self.model_hashes = None
        self.translator = None
        self.cache_writes = DeferredCacheWrites()
        self.text_preparation = ColdPreparation(self._prepare_foreground_text)
        self.translation_restart = RestartCache(self.data_root / 'cache/translations-v1.sqlite3', max_bytes=2 * 1024 * 1024, max_entries=512, write_queue=self.cache_writes)
        self.model_verification_restart = RestartCache(self.data_root / 'cache/model-verification-v1.sqlite3', max_bytes=262144, max_entries=4)
        self.translation_verification_restart = RestartCache(self.data_root / 'cache/translation-verification-v1.sqlite3', max_bytes=65536, max_entries=16)
        from .model_restart import SeededVerificationCache
        seed_path = self.model_root / 'verified-installation.json'
        self.model_verification_restart = SeededVerificationCache(self.model_verification_restart, seed_path)
        self.translation_verification_restart = SeededVerificationCache(self.translation_verification_restart, seed_path)
        self._model_lock = threading.RLock()
        self._translation_lock = threading.RLock()
        self._warmup_lock = threading.Lock()
        self.search_warmup = None
        self.vector_cache = VectorSearchCache()
        self.vector_preparation = ColdPreparation(self._prepare_foreground_vectors)
        self.search_priority = SearchPriority()
        self.cache_writes.priority = self.search_priority
        self.catalog_status = CatalogStatusCache()
        self.reference_preparation = None
        self.reference_uploads = None
        self.reference_previews = None
        self._reference_lock = threading.Lock()
        self._references_closed = False
        self.preview_lock = threading.Lock()
        self.matrices = self.vector_cache.matrices
        self.search_sessions = SearchSessions()
        self.variant_projection_cache = VariantProjectionCache()
        self.search_progress_store = ProgressRegistry()
        self.scope_cache = ScopeCache(self.database, restart=RestartCache(
            self.data_root / 'cache/scope-selection-v1.sqlite3', max_bytes=4 * 1024 * 1024,
            max_entries=2, write_queue=self.cache_writes))
        from .material_record_cache import MaterialRecordCache
        self.material_records = MaterialRecordCache(self.database, restart_path=self.data_root / 'cache/material-records-v1.sqlite3')
        self.ann_preview = AnnPreview(self.database, self.data_root, self.search_priority)
        self.identity_cache = IdentityCache(restore_min_rows=1024, restart=IdentityRestart(
            self.database, self.data_root / 'cache/identity-signatures-v1.sqlite3'))
        self.keyword_projection_cache = KeywordProjectionCache(self.database)
        self.semantic_text_index = SemanticTextIndex(self.database, self.data_root / "semantic-text-v1.sqlite3", persist_validation=True)
        self.primary_eligibility_cache = PrimaryEligibilityCache(self.database, selection_max_rows=3_000_000, persist_selection=True)
        self.search_tree = SearchTree(self.database, self.data_root / "search-tree.sqlite3", identity_cache=self.identity_cache)
        self.jobs = None
        from .desktop_indexer import IndexManager
        self.jobs = IndexManager(self)
        from .studio import LayerStudio
        self.studio = LayerStudio(self)
        self.organization = Organization(self)
        self.library_workspaces = LibraryWorkspaces(self.database)
        from .personal_backup import PersonalBackup
        self.personal_backup = PersonalBackup(self)
        self.history = SearchHistory(self.database, self.data_root / "search-history.sqlite3")

    def models(self):
        checkpoint()
        with model_lock(self._model_lock):
            if self.runtime is None:
                if self.model_hashes is None:
                    self.model_hashes = verify_models_cached(self.model_root, self.model_verification_restart, verify_models)
                checkpoint()
                runtime = ClapRuntime(self.model_root, intra_op_threads=4,
                                      text_cache_path=self.data_root / 'cache/text-embeddings-v1.sqlite3')
                if runtime._text_restart is not None and runtime._text_restart._cache is not None:
                    runtime._text_restart._cache.write_queue = self.cache_writes
                self.runtime = runtime
                checkpoint()
            return self.runtime

    def ucs_models(self):
        checkpoint()
        with model_lock(self._model_lock):
            if self.ucs is None:
                self.models()
                self.ucs = UCSModels(self.model_root, providers=["CPUExecutionProvider"])
            return self.ucs

    def _prepare_foreground_text(self):
        prepare = getattr(self.models(), 'prepare_text', None)
        if callable(prepare):
            prepare()

    def _prepare_foreground_vectors(self):
        with catalog_read(self.database) as connection:
            self.vector_cache.prepare(connection)

    def translate(self, text, *, prepare_text=False):
        checkpoint()
        if not isinstance(text, str):
            raise ValueError("Translation input must be text")
        if not contains_chinese(text):
            return {"original": text, "translated": text, "model": None}
        prepared = prepare_query_terms(text)
        if not contains_chinese(prepared):
            return {"original": text, "translated": prepared, "model": "native-sfx-terms-v1"}
        binding = translation_binding(self.model_root, prepared)
        saved = self.translation_restart.get(binding) if binding is not None else None
        if saved is not None:
            try:
                translated = saved.decode('utf8')
                if translated.strip():
                    return {"original": text, "translated": translated, "model": "local-marian-native-terms-beam4-runs-v4"}
            except UnicodeError:
                pass
        from .prepared_sessions import native_enabled
        if prepare_text and native_enabled():
            self.text_preparation.start()
            self.vector_preparation.start()
        with model_lock(self._translation_lock):
            if self.translator is None:
                translator = LocalTranslator(self.model_root, verification_cache=self.translation_verification_restart)
                self.translator = translator
                checkpoint()
            translated = translate_search_text(prepared, self.translator)
            if binding is not None and translated.strip():
                self.translation_restart.put(binding, translated.encode('utf8'))
            return {"original": text, "translated": translated,
                    "model": "local-marian-native-terms-beam4-runs-v4"}

    def _warm_translation(self):
        with model_lock(self._translation_lock):
            if self.translator is None:
                self.translator = LocalTranslator(self.model_root, verification_cache=self.translation_verification_restart)
            checkpoint()
        return self.translate("声音")

    def start_search_warmup(self, delay_seconds=0):
        from .search_warmup import SearchWarmupLanes

        def warm_text():
            runtime = self.models()
            self._warm_checkpoint()
            prepare = getattr(runtime, "prepare_text", None)
            if callable(prepare):
                prepare()
            self._warm_checkpoint()
            runtime.embed_text("sound effect")

        with self._warmup_lock:
            if self.search_warmup is not None or os.environ.get("SFX_DISABLE_SEARCH_WARMUP") == "1":
                return
            with catalog_read(self.database) as connection:
                has_vectors = connection.execute("SELECT 1 FROM vector_rows LIMIT 1").fetchone() is not None
            lanes = {"catalog": [("startup_catalog", lambda: startup_catalog.seed(self)),
                                 ("catalog", self._warm_search_catalog)]}
            if has_vectors:
                lanes["models"] = [("text_encoder", warm_text)]
                lanes["translation"] = [("translation", self._warm_translation)]
            self.search_warmup = SearchWarmupLanes(lanes, delay_seconds=delay_seconds, priority=self.search_priority)
            self.search_warmup.start()

    def _warm_checkpoint(self):
        checkpoint()
        if self.search_warmup is not None:
            self.search_warmup.background_checkpoint()

    def _warm_search_catalog(self):
        with catalog_read(self.database) as connection:
            allowed = set()
            cursor = connection.execute("SELECT id FROM audio_files WHERE available=1")
            while True:
                self._warm_checkpoint()
                batch = cursor.fetchmany(500)
                if not batch:
                    break
                allowed.update(row[0] for row in batch)
            with self.primary_eligibility_cache.scope(connection) as scope:
                allowed = self.primary_eligibility_cache.eligible_ids(connection, scope, allowed, full_browse=True)
            self._warm_checkpoint()
            self.semantic_text_index.search(connection, '"sound"')
            self._warm_checkpoint()
            self.identity_cache.capture(connection, allowed)
            self._warm_checkpoint()
            embedding = np.zeros(DIMENSION, dtype=np.float32)
            embedding[0] = 1
            self.vector_cache.search(connection, embedding, allowed, 0)
            if os.environ.get('SFX_PREPARE_MATERIAL_RECORDS', '0') == '1':
                self._warm_checkpoint()
                self.material_records.prepare(connection, checkpoint=self._warm_checkpoint, restore_only=True)

    def health(self, **unused):
        with connect(self.database) as connection:
            connection.execute("BEGIN")
            counts = self.catalog_status.counts(connection)
            imports = imported_libraries(connection, self.data_root)
        return {"protocolVersion": 1, "embeddingSpaceId": SPACE, "dimension": DIMENSION,
                "capabilities": {"libraryWorkspaces": 1, "searchResultFacets": 1, "progressiveSearch": 1},
                **counts, "dataRoot": str(self.data_root), "importedLibraries": imports,
                "modelRoot": str(self.model_root), "ffmpeg": str(resolve_ffmpeg() or ""),
                "freeBytes": shutil.disk_usage(self.data_root).free,
                "translationAvailable": (self.model_root / "translation/manifest.json").is_file(),
                "exactTranslationMath": exact_translation_math_available(),
                "searchHistory": {key: value for key, value in self.history.status(receipt_ids=[]).items() if key != "receipts"},
                "searchWarmup": self.search_warmup.status() if self.search_warmup is not None else {"state": "idle"},
                "annPreview": self.ann_preview.status()}

    def import_index(self, source: str, source_models: str):
        hashes = verify_models(self.model_root, Path(source_models))
        result = import_soundseeker(self.database, self.data_root, Path(source), hashes)
        if not result.get("reused"):
            self.vector_cache.clear()
        return result

    def _filters(self, filters: dict, inline_conditions=()):
        filters = validate_filters(filters)
        conditions = ["a.available=1", VISIBLE_INDEXED_AUDIO]
        params = []
        for name, expression in (("libraryId", "a.library_id=?"), ("ucs", "d.ucs_catid=?"),
                                 ("extension", "a.extension=?"), ("channels", "d.channels=?"),
                                 ("minDuration", "d.duration_ms>=?*1000"), ("maxDuration", "d.duration_ms<=?*1000")):
            if filters.get(name) not in (None, ""):
                conditions.append(expression)
                params.append(filters[name])
        for field, comparison, value in inline_conditions:
            column = "d.duration_ms" if field == "duration" else "a.extension"
            conditions.append(f"{column}{comparison}?")
            params.append(value)
        if "libraryIds" in filters:
            conditions.append("a.library_id IN (SELECT value FROM json_each(?))")
            params.append(json.dumps(filters["libraryIds"]))
        if filters.get("ucsCategory"):
            conditions.append("coalesce(d.ucs_category,'')=? COLLATE BINARY")
            params.append("" if filters["ucsCategory"] == "__uncategorized__" else filters["ucsCategory"])
        if filters.get("favorite"):
            conditions.append("EXISTS(SELECT 1 FROM favorites f WHERE f.file_id=a.id)")
        if filters.get("tag"):
            conditions.append("EXISTS(SELECT 1 FROM file_tags t WHERE t.file_id=a.id AND t.tag=?)")
            params.append(filters["tag"])
        if filters.get("playlistId"):
            conditions.append("EXISTS(SELECT 1 FROM playlist_items p WHERE p.file_id=a.id AND p.collection_id=?)")
            params.append(filters["playlistId"])
        if "pathPrefix" in filters:
            from .path_navigation import path_prefix_filter
            condition, values = path_prefix_filter(self.database, filters["pathPrefix"], filters.get("libraryId"))
            conditions.append(condition)
            params.extend(values)
        return " AND ".join(conditions), params

    def browse_paths(self, library_id: str, parent_path: str | None = None):
        from .path_navigation import browse_paths
        return browse_paths(self.database, library_id, parent_path)

    def list_workspaces(self):
        return self.library_workspaces.list()

    def save_workspace(self, name, library_ids, id=None):
        return self.library_workspaces.save(name, library_ids, id)

    def remove_library(self, library_id):
        from .library_removal import remove_library
        return remove_library(self, library_id)

    def delete_workspace(self, workspace_id):
        return self.library_workspaces.delete(workspace_id)

    def select_workspace(self, workspace_id):
        return self.library_workspaces.select(workspace_id)

    def search_result_facets(self, session_id=None, tree_node_id=None):
        return search_result_facets(self, session_id, tree_node_id)

    def similarity_variants(self, session_id=None, tree_node_id=None, offset=0, limit=200, group_id=None):
        return similarity_variants(self, session_id, tree_node_id, offset, limit, group_id)

    def _semantic(self, connection, embedding, allowed: set[int], limit: int, *, strict_scores=False):
        if strict_scores:
            return self.vector_cache.search(connection, embedding, allowed, limit, strict_scores=True)
        return self.vector_cache.search(connection, embedding, allowed, limit)

    def _search_page(self, snapshot, limit, offset, started, connection=None, *, refresh_history=True):
        search_stage("page")
        with catalog_read(self.database) if connection is None else nullcontext(connection) as connection:
            if snapshot.member_signatures is not None:
                with search_detail('page_identity'):
                    validate_members(connection, snapshot, offset, limit, identity_cache=self.identity_cache)
            page_rows = snapshot.rows[offset:offset + limit]
            with search_detail('page_records'):
                results = self._scored_records(connection, page_rows)
        history = snapshot.metadata.get("historyReceipt")
        with search_detail('page_history'):
            history_receipt = (self.history.receipt(history['receiptId']) if refresh_history else copy.deepcopy(history)) if history else None
        return {**copy.deepcopy(snapshot.metadata),
                **({"retrieval": copy.deepcopy(snapshot.metadata["retrieval"])} if "retrieval" in snapshot.metadata else {}),
                **({"historyReceipt": history_receipt} if history else {}),
                "sessionId": snapshot.token, "results": results,
                "total": len(snapshot.rows), "hasMore": offset + len(results) < len(snapshot.rows),
                "totalIsExact": not snapshot.metadata.get("approximate", False), "elapsedMs": round((time.perf_counter() - started) * 1000)}

    def _scored_records(self, connection, page_rows):
        records = self._records(connection, [int(row["id"]) for row in page_rows])
        results = []
        for row in page_rows:
            checkpoint()
            try:
                item = records[int(row["id"])]
            except KeyError as error:
                raise ValueError("结果中的素材已从索引删除，请重新搜索；未自动替换结果") from error
            for output, field in (("score", "score"), ("keywordScore", "keyword"), ("semanticScore", "semantic")):
                item[output] = float(row[field]) if np.isfinite(row[field]) else None
            results.append(item)
        return results

    def _refine_keywords(self, parent, options, limit, offset, started, *, query, inline_conditions):
        predicate = compile_keyword_query(query)
        where, parameters = self._filters(options["filters"], inline_conditions)
        name_column = "a.file_name" if (predicate.required or predicate.blank) and options["sort"] == "name" else "NULL"
        duration_column = "d.duration_ms" if (predicate.required or predicate.blank) and options["sort"] == "duration" else "NULL"
        projection = f"a.id,{name_column} AS file_name,{duration_column} AS duration_ms"
        selected = []
        eligible_count = 0
        with catalog_read(self.database) as connection, (
            self.keyword_projection_cache.scope(connection, parent.rows["id"]) if predicate.required else nullcontext(None)
        ) as projection_scope, self.primary_eligibility_cache.scope(connection) as eligibility_scope:
            require_filter_libraries(connection, options["filters"])
            validate_members(connection, parent, identity_cache=self.identity_cache)
            revision_join = ""
            if projection_scope is not None:
                if projection_scope.trusted:
                    revision_join = " LEFT JOIN main.catalog_keyword_revisions r ON r.file_id=a.id"
                    projection += ",r.revision"
                else:
                    projection += ",NULL AS revision"
            for start in range(0, len(parent.rows), 500):
                checkpoint()
                file_ids = parent.rows["id"][start:start + 500].tolist()
                statement = ("SELECT " + projection + " "
                             "FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id" + revision_join + " WHERE " + where
                             + " AND a.id IN (" + ",".join("?" for _ in file_ids) + ")")
                records = {row["id"]: row for row in connection.execute(statement, [*parameters, *file_ids])}
                eligible_ids = self.primary_eligibility_cache.eligible_ids(connection, eligibility_scope, records)
                records = {file_id: row for file_id, row in records.items() if file_id in eligible_ids}
                checkpoint()
                eligible_count += len(records)
                if not predicate.required and not predicate.blank:
                    continue
                texts = (self.keyword_projection_cache.project(connection, projection_scope, {file_id: row["revision"] for file_id, row in records.items()})
                         if projection_scope is not None else {})
                for position, file_id in enumerate(file_ids, start):
                    checkpoint()
                    record = records.get(file_id)
                    if record is None:
                        continue
                    if predicate.blank:
                        selected.append((position, file_id, record["file_name"], record["duration_ms"]))
                        continue
                    if predicate.matches(texts[file_id]):
                        selected.append((position, file_id, record["file_name"], record["duration_ms"]))
            if options["sort"] == "name":
                selected.sort(key=lambda item: (item[2].casefold(), item[1]))
            elif options["sort"] == "duration":
                selected.sort(key=lambda item: (item[3] is None, item[3] or 0, item[1]))
            elif options["sort"] == "random":
                np.random.default_rng().shuffle(selected)
            checkpoint()
            positions = np.asarray([item[0] for item in selected], dtype=np.int64)
            rows = parent.rows[positions].copy()
            signatures = np.frombuffer(parent.member_signatures, dtype=np.uint8).reshape(-1, 32)[positions].tobytes()
            previous = parent.metadata.get("refinement")
            origin = (copy.deepcopy(previous["scoreOrigin"]) if isinstance(previous, dict) and previous.get("policy") == REFINEMENT_POLICY
                      else {"mode": parent.metadata.get("mode"), "query": parent.metadata.get("query", ""),
                            "translatedQuery": parent.metadata.get("translatedQuery"), "retrieval": copy.deepcopy(parent.metadata.get("retrieval")),
                            "personalizationMode": parent.metadata.get("personalizationMode", "neutral"),
                            "personalizationPolicy": parent.metadata.get("personalizationPolicy"),
                            "referenceId": (parent.executed_options or {}).get("referenceId"),
                            **({"externalReference": copy.deepcopy(parent.metadata["externalReference"])} if "externalReference" in parent.metadata else {})})
            metadata = {"warning": parent.metadata.get("warning"), "query": options["query"], "mode": "keyword", "sort": options["sort"],
                        "approximate": bool(parent.metadata.get("approximate")),
                        "translatedQuery": None, "withinResults": True, "scopeTotal": len(parent.rows),
                        "refinement": {"version": 1, "policy": REFINEMENT_POLICY, "projectionPolicy": PROJECTION_POLICY,
                                       "orderPolicy": "parent" if options["sort"] == "relevance" else options["sort"],
                                       "eligibleCount": eligible_count, "matchedCount": len(rows), "scoreOrigin": origin}}
            prepared = self.search_sessions.prepare_rows(rows, metadata, executed_options=options, member_signatures=signatures,
                                                        parent_binding=(parent.binding, parent.tree_node_id))
        commit()
        snapshot = self.search_sessions.publish(prepared)
        return self._search_page(snapshot, limit, offset, started)

    def search_progress(self, progress_id):
        return self.search_progress_store.status(progress_id)

    def _publish_search_preview(self, connection, ranked, keyword, semantic, *, approximate):
        if not preview_requested():
            return
        try:
            selected = ranked[:200]
            records = self._records(connection, [int(pair[0]) for pair in selected])
            result = []
            for file_id, score in selected:
                checkpoint()
                item = records.get(int(file_id))
                if item is None:
                    continue
                item.update(score=score, keywordScore=keyword.get(file_id), semanticScore=semantic.get(file_id))
                for field in ('score', 'keywordScore', 'semanticScore'):
                    item[field] = float(item[field]) if item[field] is not None and np.isfinite(item[field]) else None
                result.append(item)
            publish_preview(result, approximate=approximate, stage='candidates' if approximate else 'finalizing')
        except RequestCancelled:
            raise
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            pass

    def _publish_ann_preview(self, connection, embedding, allowed, keyword, mode):
        if not preview_requested() or self.ann_preview is None:
            return
        try:
            self.ann_preview.start()
            self.ann_preview.refresh()
            candidates = self.ann_preview.search(connection, np.asarray(embedding, dtype=np.float32).reshape(-1), allowed, limit=1024)
            if not candidates:
                return
            semantic = {}
            for file_id, score in candidates[:4096]:
                checkpoint()
                if file_id in allowed and np.isfinite(score):
                    semantic[file_id] = max(semantic.get(file_id, -float('inf')), float(score))
            ordered = sorted(semantic.items(), key=lambda pair: (-pair[1], pair[0]))
            if not ordered:
                return
            keywords = {file_id: score for file_id, score in keyword if file_id in semantic}
            ranked = (fuse_rankings(ordered, keywords) if mode == 'hybrid'
                      else [(file_id, 1.0 / (61 + position)) for position, (file_id, score) in enumerate(ordered)])
            self._publish_search_preview(connection, ranked, keywords, semantic, approximate=True)
        except RequestCancelled:
            raise
        except Exception:
            pass

    @trace_search
    @progressive_search
    def search(self, query="", mode="hybrid", limit=200, offset=0, filters=None, reference_id=None, sort="relevance", session_id=None, within_session=None, personalization_mode="neutral", external_reference=None, retrieval_policy=None, tree_node_id=None, within_tree_node_id=None):
        checkpoint()
        started = time.perf_counter()
        limit = max(1, min(int(limit), 500))
        offset = max(0, min(int(offset), self.search_sessions.max_rows))
        if tree_node_id is not None:
            if (query or mode != "hybrid" or filters is not None or reference_id is not None or sort != "relevance"
                    or session_id is not None or within_session is not None or personalization_mode != "neutral"
                    or external_reference is not None or retrieval_policy is not None or within_tree_node_id is not None):
                raise ValueError("恢复搜索树只接受节点标识、偏移和页大小，不能混入新查询条件")
            search_stage("history_restore")
            prepared = self.search_tree.load(tree_node_id, self.search_sessions)
            search_stage("identity_validation")
            with catalog_read(self.database) as connection:
                validate_members(connection, prepared, identity_cache=self.identity_cache)
                result = self._search_page(prepared, limit, offset, started, connection)
                commit()
                self.search_sessions.publish(prepared)
            return result
        if within_tree_node_id is not None and (within_session is not None or session_id is not None):
            raise ValueError("持久父范围不能与内存父范围或分页快照混用")
        if session_id is not None:
            if query or mode != "hybrid" or filters or reference_id is not None or external_reference is not None or sort != "relevance" or within_session is not None or personalization_mode != "neutral" or retrieval_policy is not None:
                raise ValueError("分页只接受快照标识、偏移和页大小，不能混入新查询条件")
            result = self._search_page(self.search_sessions.get(session_id), limit, offset, started)
            commit()
            return result
        options = search_options({"query": query, "mode": mode, "filters": {} if filters is None else filters, "referenceId": reference_id, "sort": sort, "personalizationMode": personalization_mode, "retrievalPolicy": retrieval_policy,
                                  **({"externalReference": external_reference} if external_reference is not None else {})},
                                 keyword_refinement=(within_session is not None or within_tree_node_id is not None)
                                 and mode == "keyword" and reference_id is None and external_reference is None)
        query, inline_conditions = split_inline_filters(options["query"])
        filters = options["filters"]
        if within_tree_node_id is not None:
            search_stage("history_restore")
        parent = (self.search_tree.load(within_tree_node_id, self.search_sessions) if within_tree_node_id is not None
                  else self.search_sessions.get(within_session) if within_session is not None else None)
        search_stage("validation")
        external_reference = options.get("externalReference")
        has_reference = reference_id is not None or external_reference is not None
        if parent is not None and mode == "keyword" and not has_reference:
            return self._refine_keywords(parent, options, limit, offset, started, query=query, inline_conditions=inline_conditions)
        where, params = self._filters(filters, inline_conditions)
        checkpoint()
        keyword = []
        semantic = []
        semantic_failed = False
        execution = None
        warning = None
        translated_query = None
        name_sort = sort == "name" or (sort == "relevance" and not query and not has_reference)
        prefetch_sort = parent is None and not query and not has_reference and (name_sort or sort == "duration")
        keyword_sql_scope = bool(query) and mode == "keyword" and parent is None and not has_reference
        with catalog_read(self.database) as connection:
            require_filter_libraries(connection, filters)
            startup_binding = startup_catalog.capture(connection, options, limit=limit, offset=offset, has_parent=parent is not None)
            if parent is not None:
                validate_members(connection, parent, identity_cache=self.identity_cache)
            if external_reference is not None:
                with model_lock(self._model_lock):
                    if self.model_hashes is None:
                        self.model_hashes = verify_models(self.model_root)
                    checkpoint()
                if self.model_hashes.get(AUDIO_MODEL_PATH) != external_reference["modelSha256"]:
                    raise ValueError("外部参考的CLAP模型版本不同，请重新选择原音频生成参考")
            if query and mode != "keyword" and not has_reference and contains_chinese(query):
                search_stage("translation")
                try:
                    translated_query = self.translate(query, prepare_text=True)["translated"]
                except RequestCancelled:
                    raise
                except Exception as error:
                    warning = str(error)
            checkpoint()
            search_stage("scope")
            base = " FROM audio_files a"
            if ((prefetch_sort and sort == "duration")
                    or any(field == "duration" for field, _, _ in inline_conditions)
                    or any(filters.get(name) not in (None, "") for name in ("ucs", "ucsCategory", "channels", "minDuration", "maxDuration"))):
                base += " LEFT JOIN audio_details d ON d.file_id=a.id"
            catalog = None
            if keyword_sql_scope:
                # The FTS statements below already apply the exact catalog predicates.
                allowed = set()
            elif prefetch_sort:
                catalog = {}
                field = "a.file_name" if name_sort else "d.duration_ms"
                cursor = connection.execute("SELECT a.id," + field + base + " WHERE " + where, params)
                while True:
                    checkpoint()
                    rows = cursor.fetchmany(500)
                    if not rows:
                        break
                    catalog.update(rows)
                allowed = set(catalog)
            else:
                comparisons = tuple((comparison, value) for field, comparison, value in inline_conditions if field == "duration")
                duration_scope = None
                if comparisons:
                    static_where, static_params = self._filters(filters, tuple(condition for condition in inline_conditions if condition.field != "duration"))
                    duration_scope = DurationScope(static_where, tuple(static_params), comparisons)
                allowed = self.scope_cache.select(connection, base, where, params,
                                                  cacheable=not any(filters.get(name) for name in ('favorite', 'tag', 'playlistId')),
                                                  duration_scope=duration_scope)
            checkpoint()
            if parent is not None:
                allowed.intersection_update(int(file_id) for file_id in parent.rows["id"])
            if reference_id is not None:
                if sort in SIMILARITY_SORTS and reference_id not in allowed:
                    raise ValueError("参考素材不在本次搜索范围内；未扩大范围")
                allowed.discard(int(reference_id))
            if not keyword_sql_scope:
                with self.primary_eligibility_cache.scope(connection) as eligibility_scope:
                    if prefetch_sort and not filters and not inline_conditions:
                        allowed = self.primary_eligibility_cache.eligible_ids(connection, eligibility_scope, allowed, full_browse=True)
                    else:
                        allowed = self.primary_eligibility_cache.eligible_ids(connection, eligibility_scope, allowed)
            candidate_count = len(allowed)
            search_stage("keyword")
            if query and mode == "hybrid" and not has_reference:
                expression = compile_semantic_terms(translated_query or query)
                library_scope = set(filters["libraryIds"]) if "libraryIds" in filters else None
                if filters.get("libraryId"):
                    library_scope = {filters["libraryId"]} if library_scope is None else library_scope & {filters["libraryId"]}
                if (options.get("retrievalPolicy") or {}).get("mode") == "fast":
                    raw_keyword = self.semantic_text_index.search(connection, expression, library_scope, fast=True)
                else:
                    raw_keyword = self.semantic_text_index.search(connection, expression, library_scope)
                keyword = sorted(normalize_bm25(raw_keyword).items(), key=lambda pair: (-pair[1], pair[0]))
            elif query and mode in ("keyword", "hybrid"):
                expression = fts_query(query)
                statement = "SELECT a.id,bm25(detail_fts) FROM detail_fts CROSS JOIN audio_files a ON a.id=detail_fts.rowid LEFT JOIN audio_details d ON d.file_id=a.id WHERE detail_fts MATCH ? AND " + where
                fallback = "SELECT a.id,bm25(audio_files_fts) FROM audio_files_fts CROSS JOIN audio_files a ON a.id=audio_files_fts.rowid LEFT JOIN audio_details d ON d.file_id=a.id WHERE d.file_id IS NULL AND audio_files_fts MATCH ? AND " + where
                unique_keyword = {}
                for term in (expression, fts_query(translated_query)) if translated_query else (expression,):
                    for sql in (statement, fallback):
                        checkpoint()
                        for file_id, negative_score in connection.execute(sql, [term, *params]):
                            if keyword_sql_scope or file_id in allowed:
                                unique_keyword[file_id] = max(unique_keyword.get(file_id, 0), -negative_score)
                if keyword_sql_scope:
                    search_stage("scope")
                    with self.primary_eligibility_cache.scope(connection) as eligibility_scope:
                        allowed = self.primary_eligibility_cache.eligible_ids(connection, eligibility_scope, unique_keyword)
                    search_stage("keyword")
                keyword = sorted(unique_keyword.items(), key=lambda result: (-result[1], result[0]))
            checkpoint()
            if (query or has_reference) and mode != "keyword":
                search_stage("encoding")
                try:
                    if external_reference is not None:
                        embedding = np.asarray(external_reference["embedding"], dtype=np.float32)
                    elif reference_id is not None:
                        match = connection.execute("SELECT g.*,v.row_index FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id WHERE g.state='active' AND v.file_id=? ORDER BY g.activated_at DESC LIMIT 1", (int(reference_id),)).fetchone()
                        if match:
                            matrix = np.memmap(match["matrix_path"], dtype="<f4", mode="r", shape=(match["row_count"], DIMENSION))
                            embedding = matrix[match["row_index"]].copy()
                            del matrix
                        else:
                            runtime = self.models()
                            source = self.file_path(reference_id)
                            checkpoint()
                            embedding = runtime.embed_audio(source)
                    elif contains_chinese(query) and not translated_query:
                        raise ValueError(warning or "本地中文翻译不可用")
                    else:
                        runtime = self.models()
                        checkpoint()
                        embedding = runtime.embed_text(translated_query or query)
                    checkpoint()
                    if sort == 'relevance' and personalization_mode == 'neutral' and options.get('retrievalPolicy') is None:
                        search_stage('ann_preview')
                        self._publish_ann_preview(connection, embedding, allowed, keyword, mode)
                    search_stage("vectors")
                    if (options.get("retrievalPolicy") or {}).get("mode") == "fast":
                        if self.ann_preview is not None:
                            self.ann_preview.start()
                        fast_semantic, execution = fast_candidates(self, connection, embedding, allowed,
                                                             [(identifier, score) for identifier, score in keyword if identifier in allowed])
                        if fast_semantic is None:
                            semantic = self._semantic(connection, embedding, allowed, candidate_count, strict_scores=True)
                        else:
                            semantic = fast_semantic
                    elif options.get("retrievalPolicy") is not None:
                        semantic = self._semantic(connection, embedding, allowed, candidate_count, strict_scores=True)
                    else:
                        semantic = self._semantic(connection, embedding, allowed, candidate_count)
                    checkpoint()
                    if not semantic:
                        warning = "筛选范围内还没有可用 CLAP 向量"
                except (RequestCancelled, InvalidSimilarity):
                    raise
                except Exception as error:
                    semantic_failed = True
                    warning = str(error)
            checkpoint()
            search_stage("fusion")
            defer_fusion_sort = (options.get("retrievalPolicy") or {}).get("mode") in ("focused", "auto", "manual")
            keyword = [(file_id, score) for file_id, score in keyword if file_id in allowed]
            if execution and execution["backend"] == "approximate":
                keyword = keyword[:2000]
            if not query and not has_reference:
                ranked = [(file_id, None) for file_id in sorted(allowed)]
            elif mode == "hybrid" and not has_reference and semantic:
                ranked = fuse_catalog_rankings(semantic, dict(keyword), sort_results=not defer_fusion_sort, columnar=defer_fusion_sort)
            elif not keyword or not semantic:
                ranked = [(file_id, 1.0 / (60 + rank + 1)) for rank, (file_id, _) in enumerate(keyword or semantic)]
            else:
                ranks = {}
                for candidates in (keyword, semantic):
                    for rank, (file_id, _) in enumerate(candidates):
                        ranks[file_id] = ranks.get(file_id, 0.0) + 1.0 / (60 + rank + 1)
                ranked = sorted(ranks.items(), key=lambda pair: (-pair[1], pair[0]))
            checkpoint()
            effective_policy = ({"version": 1, "mode": "focused"} if execution and execution["backend"] == "complete" else options.get("retrievalPolicy"))
            ranked, retrieval = apply_retrieval_policy(ranked, keyword, semantic, effective_policy,
                                                       mode=mode, has_query=bool(query or has_reference), semantic_failed=semantic_failed)
            if execution:
                retrieval["requestedMode"] = "fast"
            if query and mode == "hybrid" and not has_reference and semantic:
                if defer_fusion_sort:
                    ranked.sort(key=lambda pair: pair[1], reverse=True)
                retrieval["rankingAlgorithm"] = "native-bm25-clap-v1"
                retrieval["keywordExpression"] = expression
            checkpoint()
            if personalization_mode != "neutral" and sort == "relevance" and (query or has_reference):
                search_stage("personalization")
                ranked = personalize_rankings(connection, ranked, personalization_mode)
            search_stage("sorting")
            ranked = apply_result_limit(ranked, retrieval, options.get("retrievalPolicy"))
            if catalog is None and (name_sort or sort == "duration"):
                catalog = {}
                sort_query = "SELECT a.id,a.file_name FROM audio_files a" if name_sort else "SELECT a.id,d.duration_ms FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id"
                for start in range(0, len(ranked), 500):
                    checkpoint()
                    file_ids = [pair[0] for pair in ranked[start:start + 500]]
                    catalog.update(connection.execute(sort_query + " WHERE a.id IN (" + ",".join("?" for _ in file_ids) + ")", file_ids))
            if name_sort:
                ranked.sort(key=lambda pair: (catalog[pair[0]].casefold(), pair[0]))
            elif sort == "duration":
                ranked.sort(key=lambda pair: (catalog[pair[0]] is None, catalog[pair[0]] or 0, pair[0]))
            elif sort == "random":
                np.random.default_rng().shuffle(ranked)
            elif sort in SIMILARITY_SORTS:
                scores = dict(semantic)
                direction = 1 if sort == "similarity-asc" else -1
                ranked.sort(key=lambda pair: (direction * scores[pair[0]], pair[0]))
            if len(ranked) > self.search_sessions.max_rows:
                raise ValueError("搜索结果超过快照容量，请先缩小素材库或筛选范围")
            keyword_scores, semantic_scores = dict(keyword), dict(semantic)
            approximate = bool((execution and execution["backend"] == "approximate") or (parent and parent.metadata.get("approximate")))
            self._publish_search_preview(connection, ranked, keyword_scores, semantic_scores, approximate=approximate)
            search_stage("snapshot")
            signatures = self.identity_cache.capture(connection, (file_id for file_id, score in ranked))
            prepared = self.search_sessions.prepare(ranked, keyword_scores, semantic_scores, {
                "warning": warning, "query": options["query"], "mode": mode, "sort": sort, "translatedQuery": translated_query, "retrieval": retrieval,
                "approximate": approximate, **({"searchExecution": execution} if execution else {}),
                **({"externalReference": {key: value for key, value in external_reference.items() if key != "embedding"}} if external_reference is not None else {}),
                **({"personalizationMode": personalization_mode, "personalizationPolicy": PERSONALIZATION_POLICY} if personalization_mode != "neutral" else {}),
                "withinResults": parent is not None, "scopeTotal": len(parent.rows) if parent is not None else None},
                executed_options=options, member_signatures=signatures,
                parent_binding=(parent.binding, parent.tree_node_id) if parent is not None else None)
        commit()
        search_stage("history")
        history_receipt = self.organization.record_search(options) if parent is None and (options["query"] or has_reference) else None
        snapshot = self.search_sessions.publish(prepared, {"historyReceipt": history_receipt} if history_receipt else {})
        result = self._search_page(snapshot, limit, offset, started, refresh_history=False)
        if startup_binding is not None:
            search_stage("startup_cache")
            startup_catalog.publish(self.database, startup_binding, result)
        return result

    def list_search_nodes(self):
        return self.search_tree.list()

    def save_search_node(self, node_id, session_id, parent_id=None):
        return self.search_tree.save(node_id, session_id, parent_id, self.search_sessions)

    def update_search_node(self, node_id, **updates):
        return self.search_tree.update(node_id, **updates)

    def delete_search_node(self, node_id):
        return self.search_tree.delete(node_id)

    def _record(self, connection, file_id):
        row = connection.execute("SELECT a.*,d.*,EXISTS(SELECT 1 FROM favorites f WHERE f.file_id=a.id) AS favorite FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id WHERE a.id=?", (int(file_id),)).fetchone()
        if row is None:
            raise ValueError("Audio file no longer exists in the index")
        return self._record_from_row(row)

    def _records(self, connection, file_ids):
        cached = self.material_records.get(connection, file_ids)
        if cached is not None:
            favorites = set()
            for start in range(0, len(file_ids), 500):
                checkpoint()
                batch = file_ids[start:start + 500]
                favorites.update(row[0] for row in connection.execute(
                    'SELECT file_id FROM favorites WHERE file_id IN (' + ','.join('?' for _ in batch) + ')', batch))
            return {identifier: self._record_from_row({**row, 'favorite': identifier in favorites})
                    for identifier, row in cached.items()}
        records = {}
        for start in range(0, len(file_ids), 500):
            checkpoint()
            batch = file_ids[start:start + 500]
            rows = connection.execute(
                "SELECT a.*,d.duration_ms,d.sample_rate,d.channels,d.description,d.ucs_catid,"
                "d.ucs_category,d.ucs_subcategory,d.ucs_confidence,d.vendor,d.collection,"
                "EXISTS(SELECT 1 FROM favorites f WHERE f.file_id=a.id) AS favorite "
                "FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id WHERE a.id IN ("
                + ",".join("?" for _ in batch) + ")", batch)
            records.update((row["id"], self._record_from_row(row)) for row in rows)
        return records

    @staticmethod
    def _record_from_row(row):
        return {"id": row["id"], "libraryId": row["library_id"], "path": row["path"], "fileName": row["file_name"],
                "extension": row["extension"], "parentPath": row["parent_path"], "sizeBytes": row["size_bytes"],
                "durationMs": row["duration_ms"], "sampleRate": row["sample_rate"], "channels": row["channels"],
                "description": row["description"] or "", "ucsCatid": row["ucs_catid"] or "",
                "ucsCategory": row["ucs_category"] or "", "ucsSubcategory": row["ucs_subcategory"] or "",
                "ucsConfidence": row["ucs_confidence"], "vendor": row["vendor"] or "", "collection": row["collection"] or "",
                "favorite": bool(row["favorite"]), "available": bool(row["available"]), "score": None}

    def facets(self, filters=None):
        filters = validate_filters({} if filters is None else filters)
        where, parameters = self._filters(filters)
        with catalog_read(self.database) as connection, self.primary_eligibility_cache.scope(connection) as eligibility_scope:
            require_filter_libraries(connection, filters)
            grouped = {}
            cache = self.primary_eligibility_cache
            def category_rows():
                cursor = connection.execute("SELECT a.id,d.ucs_catid,d.ucs_category,d.ucs_subcategory FROM audio_details d JOIN audio_files a ON a.id=d.file_id WHERE " + where + " AND d.ucs_catid!=''", parameters)
                for position, row in enumerate(cursor):
                    if position % 500 == 0:
                        checkpoint()
                    yield row

            large = (not filters and eligibility_scope.trusted and connection.execute(
                "SELECT 1 FROM main.audio_files LIMIT 1 OFFSET ?", (cache.max_rows,)).fetchone() is not None)
            if large:
                # Match the home selection, then stream category labels in their original order.
                ids = []
                cursor = connection.execute("SELECT a.id FROM audio_files a WHERE " + where, parameters)
                while rows := cursor.fetchmany(500):
                    checkpoint()
                    ids.extend(row[0] for row in rows)
                eligible_ids = cache.eligible_ids(connection, eligibility_scope, ids, full_browse=True)
                del ids
                categories_with_ids = category_rows()
            else:
                categories_with_ids = list(category_rows())
                eligible_ids = cache.eligible_ids(connection, eligibility_scope, (row[0] for row in categories_with_ids)) if categories_with_ids else set()
            for position, (file_id, catid, category, subcategory) in enumerate(categories_with_ids):
                if position % 500 == 0:
                    checkpoint()
                if file_id in eligible_ids:
                    entry = grouped.get(catid)
                    if entry is None:
                        entry = grouped[catid] = {"catid": catid, "category": category, "subcategory": subcategory, "count": 0}
                    entry["count"] += 1
            categories = sorted(grouped.values(), key=lambda entry: (entry["category"], entry["subcategory"]))
            history = {row[0]: row[1] for row in connection.execute("SELECT query,max(used_at) AS latest FROM search_history GROUP BY query ORDER BY latest DESC,query DESC LIMIT 20")}
        for entry in self.history.recent(limit=30):
            query = entry["options"]["query"]
            if query and entry["usedAt"] >= history.get(query, ""):
                history[query] = entry["usedAt"]
        return {"categories": translated_categories(categories, self.model_root), "history": sorted(history, key=lambda query: (history[query], query), reverse=True)[:20]}

    def detail(self, file_id):
        with connect(self.database) as connection:
            result = self._record(connection, file_id)
            result["tags"] = [row[0] for row in connection.execute("SELECT tag FROM file_tags WHERE file_id=? ORDER BY tag", (int(file_id),))]
            favorite = connection.execute("SELECT note FROM favorites WHERE file_id=?", (int(file_id),)).fetchone()
            result["favoriteNote"] = favorite[0] if favorite else ""
            row = connection.execute("SELECT metadata_json FROM audio_details WHERE file_id=?", (int(file_id),)).fetchone()
            result["metadata"] = json.loads(row[0]) if row else {}
        return result

    def file_path(self, file_id) -> Path:
        with connect(self.database) as connection:
            routes = read_routes(connection, file_id)
        return resolve_source(routes)

    def annotate(self, file_id, favorite=None, tags=None):
        with connect(self.database) as connection:
            self._record(connection, file_id)
            if favorite is not None:
                if favorite:
                    connection.execute("INSERT OR IGNORE INTO favorites(file_id) VALUES(?)", (int(file_id),))
                else:
                    connection.execute("DELETE FROM favorites WHERE file_id=?", (int(file_id),))
            if tags is not None:
                if not isinstance(tags, list) or len(tags) > 50:
                    raise ValueError("At most 50 tags are allowed")
                connection.execute("DELETE FROM file_tags WHERE file_id=?", (int(file_id),))
                connection.executemany("INSERT OR IGNORE INTO file_tags VALUES(?,?)", ((int(file_id), str(tag).strip()[:80]) for tag in tags if str(tag).strip()))
        return self.detail(file_id)

    def classify(self, file_id):
        with connect(self.database) as connection:
            row = connection.execute("SELECT g.matrix_path,g.row_count,v.row_index FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id WHERE v.file_id=? AND g.state='active' ORDER BY g.activated_at DESC LIMIT 1", (int(file_id),)).fetchone()
        if row:
            matrix = np.memmap(row[0], dtype="<f4", mode="r", shape=(row[1], DIMENSION))
            embedding = matrix[row[2]].copy()
            del matrix
        else:
            embedding = self.models().embed_audio(self.file_path(file_id))
        ucs = self.ucs_models()
        return {"classifier": ucs.classify(embedding, top_k=5)[0], "prototypes": ucs.match_prototypes(embedding, top_k=5)[0]}

    def waveform_thumbnail(self, file_id):
        from .waveform_thumbnail import waveform_thumbnail
        return waveform_thumbnail(self, file_id)

    def preview(self, file_id, phase="complete", source_identity=None, start=None, end=None, reverse=False,
                *, pitch_semitones=0, channel="all", active_threshold_dbfs=None):
        if phase == "region":
            from .region_preview import region_preview
            return region_preview(self, file_id, start, end, source_identity, reverse=reverse,
                                  pitch_semitones=pitch_semitones, channel=channel,
                                  active_threshold_dbfs=active_threshold_dbfs)
        from .request_context import checkpoint
        from .audio_clips import source_identity as identify_source
        from .waveform_preview import waveform_preview
        if phase not in ("complete", "waveform"):
            raise ValueError("Invalid preview phase")
        if (start is not None or end is not None or reverse is not False
                or type(pitch_semitones) not in (int, float) or pitch_semitones != 0
                or channel != "all" or active_threshold_dbfs is not None):
            raise ValueError("Preview ranges and transforms require the region phase")
        if source_identity is not None and (not isinstance(source_identity, str) or not re.fullmatch("[0-9a-f]{64}", source_identity)):
            raise ValueError("Invalid preview source identity")
        checkpoint()
        while not self.preview_lock.acquire(timeout=.05):
            checkpoint()
        try:
            checkpoint()
            if source_identity is not None and identify_source(self.file_path(file_id)) != source_identity:
                raise ValueError("Source changed since waveform; refresh the preview")
            result = (waveform_preview(self, file_id, expected_identity=source_identity) if phase == "waveform"
                      else self._preview(file_id, expected_identity=source_identity))
            if source_identity is not None and result["sourceIdentity"] != source_identity:
                raise ValueError("Source changed since waveform; refresh the preview")
            return result
        finally:
            self.preview_lock.release()

    def _preview(self, file_id, expected_identity=None):
        import soundfile as sf
        from .audio_clips import source_identity
        from .preview_cancellation import run_ffmpeg
        from .preview_staging import stage_preview_source
        from .request_context import checkpoint, commit
        from .waveform_preview import read_complete_preview, read_waveform, extract_waveform
        checkpoint()
        source = self.file_path(file_id)
        identity = source_identity(source)
        if expected_identity is not None and identity != expected_identity:
            raise ValueError("Source changed since waveform; refresh the preview")
        cache = self.data_root / "cache" / "previews"
        cache.mkdir(parents=True, exist_ok=True)
        key = identity + ".v3"
        destination = cache / (key + ".wav")
        metadata_path = cache / (key + ".json")
        cached_result = read_complete_preview(cache, identity, file_id)
        checkpoint()
        if cached_result is not None:
            if source_identity(source) != identity:
                raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
            commit()
            return cached_result
        token = key + "." + uuid.uuid4().hex
        temporary = cache / (token + ".partial.wav")
        temporary_metadata = cache / (token + ".partial.json")
        temporary_source = cache / (token + ".source.partial.wav")
        decode_source = source
        waveform = read_waveform(cache, identity, file_id)
        try:
            ffmpeg = resolve_ffmpeg()
            if not ffmpeg:
                raise FileNotFoundError("FFmpeg is missing")
            decode_source = stage_preview_source(source, cache / (token + ".input.partial" + source.suffix))
            run_ffmpeg([str(ffmpeg), "-v", "error", "-nostdin", "-n", "-i", str(decode_source), "-map", "0:a:0", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(temporary)])
            checkpoint()
            if waveform is None:
                try:
                    original = sf.SoundFile(decode_source)
                except RuntimeError:
                    ffmpeg = resolve_ffmpeg()
                    if not ffmpeg:
                        raise FileNotFoundError("FFmpeg is missing")
                    run_ffmpeg([str(ffmpeg), "-v", "error", "-nostdin", "-n", "-i", str(decode_source),
                                "-map", "0:a:0", "-c:a", "pcm_f32le", "-rf64", "auto", str(temporary_source)])
                    checkpoint()
                    original = sf.SoundFile(temporary_source)
                with original as audio:
                    waveform = extract_waveform(audio)
            checkpoint()
            duration = waveform["duration"]
            with sf.SoundFile(temporary) as proxy:
                if (proxy.channels != 2 or proxy.samplerate != 48000 or proxy.frames <= 0
                        or abs(proxy.frames / proxy.samplerate - duration) > 1 / 48000 + 1e-9):
                    raise ValueError("Preview proxy does not match the source audio")
            result = {**waveform, "path": str(destination), "fileId": file_id, "sourceIdentity": identity}
            output_stat = temporary.stat()
            temporary_metadata.write_text(json.dumps({"version": 3, "result": result, "bytes": output_stat.st_size, "modifiedNs": output_stat.st_mtime_ns}, allow_nan=False), encoding="utf-8")
            if source_identity(source) != identity:
                raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
            commit()
            temporary.replace(destination)
            temporary_metadata.replace(metadata_path)
        finally:
            temporary.unlink(missing_ok=True)
            temporary_metadata.unlink(missing_ok=True)
            temporary_source.unlink(missing_ok=True)
            if decode_source != source:
                decode_source.unlink(missing_ok=True)
        return result

    def prepare_clip(self, **params):
        from .audio_clips import AudioClips
        from .region_preview import FADE_FRAMES, _declick, _validate_audio
        import soundfile as sf
        result = AudioClips(self).prepare(**params)
        ffmpeg = resolve_ffmpeg()
        if not ffmpeg:
            raise FileNotFoundError("FFmpeg is missing")
        cache = self.data_root / "cache" / "previews"
        cache.mkdir(parents=True, exist_ok=True)
        destination = cache / ("clip-" + result["token"] + ".wav")
        temporary = destination.with_suffix(".partial.wav")
        try:
            subprocess.run([str(ffmpeg), "-v", "error", "-nostdin", "-n", "-i", result["path"],
                            "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le",
                            "-map_metadata", "-1", "-fflags", "+bitexact", str(temporary)],
                           check=True, capture_output=True, timeout=180,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            with sf.SoundFile(temporary, mode="r+") as audio:
                _validate_audio(audio)
                if audio.frames <= 0 or abs(audio.frames / audio.samplerate - result["duration"]) > 1 / 48000:
                    raise ValueError("Selection preview duration does not match the prepared clip")
                frames = audio.frames
                edge_frames = min(FADE_FRAMES, (frames + 1) // 2)
                for offset in (0, max(edge_frames, frames - edge_frames)):
                    count = min(edge_frames, frames - offset)
                    if count <= 0:
                        break
                    audio.seek(offset)
                    block = audio.read(count, dtype="int16", always_2d=True)
                    if len(block) != count:
                        raise ValueError("Selection preview ended before its validated frames")
                    _declick(block, offset, frames)
                    audio.seek(offset)
                    audio.write(block)
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {**result, "previewPath": str(destination)}

    def export(self, file_ids, destination):
        target = Path(destination).resolve()
        if not target.is_dir():
            raise ValueError("Export directory does not exist")
        if not isinstance(file_ids, list) or not 1 <= len(file_ids) <= 500:
            raise ValueError("Select between 1 and 500 files")
        exported = []
        for file_id in dict.fromkeys(file_ids):
            source = self.file_path(file_id)
            temporary = target / (".sfx-export-" + str(uuid.uuid4()) + ".tmp")
            try:
                shutil.copyfile(source, temporary)
                if digest(source) != digest(temporary):
                    raise ValueError("Export checksum mismatch")
                for suffix in range(10000):
                    final = target / (source.name if suffix == 0 else f"{source.stem}_export_{suffix}{source.suffix}")
                    try:
                        os.link(temporary, final)
                        break
                    except FileExistsError:
                        continue
                else:
                    raise ValueError("No unused export name")
                exported.append(str(final))
            finally:
                temporary.unlink(missing_ok=True)
        self.organization.record_interaction(file_ids, "export")
        return {"paths": exported, "count": len(exported)}

    def _reference_preparer(self):
        with self._reference_lock:
            if self._references_closed:
                raise RuntimeError("Reference service is closed")
            if self.reference_preparation is None:
                from .reference_preparation import ReferencePreparation
                self.reference_preparation = ReferencePreparation(self.data_root, self.model_root)
            return self.reference_preparation

    def _reference_upload_store(self):
        with self._reference_lock:
            if self._references_closed:
                raise RuntimeError("Reference service is closed")
            if self.reference_uploads is None:
                from .reference_upload import ReferenceUploads
                self.reference_uploads = ReferenceUploads(self.data_root, job_status=self.external_reference_status)
            return self.reference_uploads

    def start_external_reference(self, path):
        return self._reference_preparer().start(path)

    def begin_reference_upload(self, file_name, size):
        return self._reference_upload_store().begin(file_name, size)

    def append_reference_upload(self, token, offset, data):
        return self._reference_upload_store().append(token, offset, data)

    def seal_reference_upload(self, token):
        return self._reference_upload_store().seal(token)

    def start_reference_upload(self, token):
        def starter(path, display_name):
            return self._reference_preparer().start(str(path), display_name=display_name)
        return self._reference_upload_store().start(token, starter)

    def release_reference_upload(self, token):
        return self._reference_upload_store().release(token)

    def preview_external_reference(self, job_id):
        checkpoint()
        source, source_hash, duration = self._reference_preparer().source_for_preview(job_id)
        with self._reference_lock:
            if self._references_closed:
                raise RuntimeError("Reference service is closed")
            if self.reference_previews is None:
                from .reference_preview import ReferencePreviewCache
                self.reference_previews = ReferencePreviewCache(self.data_root)
            previews = self.reference_previews
        return {**previews.prepare(source, source_hash, duration), "jobId": job_id}

    def external_reference_status(self, job_id):
        if self.reference_preparation is None:
            raise ValueError("参考准备任务不存在或应用已重启")
        return self.reference_preparation.status(job_id)

    def cancel_external_reference(self, job_id):
        if self.reference_preparation is None:
            raise ValueError("参考准备任务不存在或应用已重启")
        return self.reference_preparation.cancel(job_id)

    def close(self):
        self.text_preparation.close()
        self.vector_preparation.close()
        self.cache_writes.close()
        self.ann_preview.close(timeout_seconds=5)
        if self.search_warmup is not None:
            while not self.search_warmup.close(timeout_seconds=.05):
                pass
        self.keyword_projection_cache.close()
        self.material_records.close()
        self.semantic_text_index.close()
        self.primary_eligibility_cache.close()
        with self._reference_lock:
            self._references_closed = True
        try:
            self.history.close(timeout=2)
        finally:
            if self.jobs:
                self.jobs.stop.set()
            self.studio.close()
            self.vector_cache.clear()
            self.catalog_status.clear()
            self.identity_cache.clear()
            self.search_progress_store.clear()
            self.scope_cache.clear()
            if self.reference_preparation is not None:
                self.reference_preparation.close()
            if self.reference_uploads is not None:
                self.reference_uploads.close()

    def dispatch(self, method: str, params: dict):
        if method in ("package_cover", "package_covers"):
            from .package_cover import package_cover, package_covers

            handler = package_cover if method == "package_cover" else package_covers
            return handler(self.database, **params)
        if method in ("library_health", "preview_library_mapping"):
            from .library_health import library_health, preview_library_mapping

            handler = library_health if method == "library_health" else preview_library_mapping
            return handler(self.database, **params)
        methods = {"health": self.health, "search": self.search, "search_progress": self.search_progress, "facets": self.facets, "browse_paths": self.browse_paths,
                   "list_workspaces": self.list_workspaces, "save_workspace": self.save_workspace,
                   "delete_workspace": self.delete_workspace, "select_workspace": self.select_workspace,
                   "search_result_facets": self.search_result_facets,
                   "similarity_variants": self.similarity_variants,
                   "list_search_nodes": self.list_search_nodes, "save_search_node": self.save_search_node,
                   "update_search_node": self.update_search_node, "delete_search_node": self.delete_search_node,
                   "start_external_reference": self.start_external_reference, "external_reference_status": self.external_reference_status, "cancel_external_reference": self.cancel_external_reference,
                   "begin_reference_upload": self.begin_reference_upload, "append_reference_upload": self.append_reference_upload,
                   "seal_reference_upload": self.seal_reference_upload, "start_reference_upload": self.start_reference_upload,
                   "release_reference_upload": self.release_reference_upload, "preview_external_reference": self.preview_external_reference,
                   "detail": self.detail, "annotate": self.annotate, "classify": self.classify,
                   "preview": self.preview, "waveform_thumbnail": self.waveform_thumbnail,
                   "prepare_clip": self.prepare_clip, "export": self.export, "import_index": self.import_index,
                   "start_scan": self.jobs.start, "jobs": self.jobs.status, "control_job": self.jobs.control,
                   "remove_library": self.remove_library,
                   "translate_zh_en": self.translate,
                   "list_projects": self.studio.list_projects, "load_project": self.studio.load,
                   "save_project": self.studio.save, "render_project": self.studio.start,
                   "delete_project": self.studio.delete_project,
                   "delete_effect_preset": self.studio.delete_effect_preset,
                   "cancel_render": self.studio.cancel,
                   "effect_presets": self.studio.presets, "render_history": self.studio.history,
                   "organization": self.organization.summary, "batch_annotate": self.organization.batch_annotate,
                   "save_collection": self.organization.save_collection, "delete_collection": self.organization.delete_collection,
                   "reorder_collections": self.organization.reorder_collections, "edit_playlist": self.organization.edit_playlist,
                   "playlist_items": self.organization.playlist_items, "save_search": self.organization.save_search,
                   "delete_search": self.organization.delete_search, "favorite_library": self.organization.favorite_library,
                   "record_interaction": self.organization.record_interaction,
                   "search_history_status": self.history.status, "retry_search_history": self.history.retry,
                   "export_personal_backup": self.personal_backup.export,
                   "preview_personal_restore": self.personal_backup.preview,
                   "restore_personal_backup": self.personal_backup.restore}
        if method not in methods:
            raise ValueError("Unknown worker method")
        foreground = method in ("translate_zh_en", "classify", "import_index", "start_scan", "start_external_reference", "start_reference_upload")
        foreground |= method == "search" and bool(params.get("query") or params.get("reference_id") or params.get("external_reference"))
        if foreground and self.search_warmup is not None:
            self.search_warmup.cancel()
        return methods[method](**params)

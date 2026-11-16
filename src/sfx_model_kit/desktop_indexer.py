from __future__ import annotations

import json
import errno
import logging
import os
import sqlite3
import stat as stat_module
import threading
import time
import uuid
from types import SimpleNamespace
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
from pathlib import Path

import numpy as np
import soundfile as sf

from .desktop_store import SPACE, connect, now, put_details, validate_matrix
from .runtime import ClapRuntime
from .ucs import UCSModels
from .index_progress import IndexProgress, read_progress
from .scan_metadata import prepare_file, persist_file, metadata_dict, load_metadata_snapshot
from .metadata_prefetch import MetadataPrefetch, metadata_workers
from .audio_discovery import is_reserved_audio_directory, is_reserved_audio_filename
from .source_io import SourceIOPool, network_path

EXTENSIONS = {".wav", ".bwf", ".aif", ".aiff", ".flac", ".ogg", ".opus", ".mp3", ".aac", ".m4a", ".wma"}
PREPROCESSING = "clap-lora-v3-mean-10s-hop5-v1"


class ScanInterrupted(Exception):
    pass


class SourceChanged(ValueError):
    pass


class VectorSourceUnavailable(ValueError):
    def __init__(self, file_id, path, message):
        super().__init__(message)
        self.file_id = file_id
        self.path = path


def read_metadata(path, check_cancel=None):
    from .embedded_metadata import extract_metadata
    return extract_metadata(path, check_cancel=check_cancel)


class IndexManager:
    def __init__(self, service):
        self.service = service
        self.stop = threading.Event()
        self.requested_stop = threading.Event()
        self.requested_action = None
        self.active_job_id = None
        self.thread = None
        self.control_lock = threading.Lock()
        self.progress = None
        self.blocked_paths = set()
        with connect(service.database) as connection:
            message = "后台扫描服务曾中断（可能是后台重启或应用关闭），任务已暂停，可继续"
            connection.execute("UPDATE ai_jobs SET state='paused',error=? WHERE state IN ('scanning','indexing','pausing','cancelling')", (message,))
            connection.execute("UPDATE ai_jobs SET error=? WHERE state='paused' AND error='应用上次退出，可继续任务'", (message,))

    def status(self):
        with connect(self.service.database) as connection:
            jobs = [dict(row) for row in connection.execute("SELECT j.*,l.name AS library_name,l.root_path AS library_root FROM ai_jobs j JOIN libraries l ON l.id=j.library_id ORDER BY j.updated_at DESC LIMIT 20")]
        live_progress = self.progress.snapshot() if self.progress is not None else None
        for job in jobs:
            progress = live_progress if live_progress and live_progress["jobId"] == job["id"] else read_progress(self.service.data_root, job["id"])
            if progress is not None:
                if job["state"] in ("paused", "cancelled", "failed"):
                    progress["stage"] = job["state"]
                job["progress"] = progress
                if progress.get("persistenceWarning"):
                    job["error"] = " · ".join(filter(None, (job.get("error"), progress["persistenceWarning"])))
                if job["state"] in ("scanning", "indexing", "pausing", "cancelling"):
                    job["current_path"] = progress.get("currentPath", job["current_path"])
        return jobs

    def start(self, root=None, job_id=None):
        with self.control_lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("已有后台索引任务，请等待完成或暂停后再开始")
            with connect(self.service.database) as connection:
                if job_id:
                    job = connection.execute("SELECT j.*,l.root_path FROM ai_jobs j JOIN libraries l ON l.id=j.library_id WHERE j.id=?", (job_id,)).fetchone()
                    if not job or job["state"] not in ("paused", "failed", "cancelled"):
                        raise ValueError("Task cannot be resumed")
                    root_path = Path(job["root_path"])
                    library_id = job["library_id"]
                else:
                    root_path = Path(root).absolute() if network_path(root) else Path(root).resolve()
                    if not network_path(root_path) and not root_path.is_dir():
                        raise ValueError("素材库目录不可访问")
                    if root_path.is_relative_to(self.service.data_root) or self.service.data_root.is_relative_to(root_path):
                        raise ValueError("素材库不能包含个人版数据目录")
                    existing = connection.execute("SELECT id FROM libraries WHERE root_path=?", (str(root_path),)).fetchone()
                    library_id = existing[0] if existing else str(uuid.uuid4())
                    connection.execute("INSERT OR IGNORE INTO libraries(id,name,root_path,status,created_at,updated_at) VALUES(?,?,?,'scanning',?,?)",
                                       (library_id, root_path.name, str(root_path), now(), now()))
                    job_id = str(uuid.uuid4())
                    connection.execute("INSERT INTO ai_jobs(id,library_id,state,updated_at) VALUES(?,?,'scanning',?)", (job_id, library_id, now()))
                if any(is_reserved_audio_directory(part) for part in root_path.parts):
                    raise ValueError('__MACOSX 是系统附属信息目录，请选择实际音效库目录')
                connection.execute("UPDATE ai_jobs SET state='scanning',completed=0,failed=0,total=0,error='',current_path='',updated_at=? WHERE id=?", (now(), job_id))
                connection.execute("UPDATE libraries SET status='scanning',updated_at=? WHERE id=?", (now(), library_id))
            self.progress = IndexProgress(self.service.data_root, job_id)
            self.stop.clear()
            self.requested_stop.clear()
            self.requested_action = None
            self.active_job_id = job_id
            self.thread = threading.Thread(target=self._run, args=(job_id, library_id, root_path), daemon=True)
            self.thread.start()
            return {"jobId": job_id, "libraryId": library_id}

    def control(self, job_id, action):
        if action == "resume":
            return self.start(job_id=job_id)
        if action not in ("pause", "cancel"):
            raise ValueError("Unknown task action")
        with self.control_lock:
            if job_id == self.active_job_id:
                self.requested_action = action
                self.requested_stop.set()
            with connect(self.service.database) as connection:
                if action == "cancel":
                    connection.execute("UPDATE ai_jobs SET state=CASE WHEN state='paused' THEN 'cancelled' ELSE 'cancelling' END,updated_at=? WHERE id=? AND state IN ('scanning','indexing','pausing','paused')", (now(), job_id))
                    connection.execute("UPDATE libraries SET status='cancelled',updated_at=? WHERE id IN (SELECT library_id FROM ai_jobs WHERE id=? AND state='cancelled')", (now(), job_id))
                else:
                    connection.execute("UPDATE ai_jobs SET state='pausing',updated_at=? WHERE id=? AND state IN ('scanning','indexing')", (now(), job_id))
        return {"jobId": job_id, "action": action}

    def _active(self, job_id):
        if self.stop.is_set():
            return False
        reader = getattr(self, '_state_reader', None)
        if reader is not None and getattr(self, '_state_reader_owner', None) == threading.get_ident():
            cursor = reader.execute('SELECT state FROM ai_jobs WHERE id=?', (job_id,))
            try:
                row = cursor.fetchone()
            finally:
                cursor.close()
            return row and row[0] in ('scanning', 'indexing')
        with connect(self.service.database) as connection:
            row = connection.execute("SELECT state FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
        return row and row[0] in ("scanning", "indexing")

    def _open_state_reader(self):
        self._close_state_reader()
        database = Path(self.service.database).resolve().as_uri() + '?mode=ro'
        self._state_reader = sqlite3.connect(database, uri=True, timeout=30, isolation_level=None)
        self._state_reader_owner = threading.get_ident()

    def _close_state_reader(self):
        reader = getattr(self, '_state_reader', None)
        self._state_reader = None
        self._state_reader_owner = None
        if reader is not None:
            reader.close()

    def _check(self, job_id):
        self._check_signal(job_id)
        if not self._active(job_id):
            raise ScanInterrupted()

    def _check_signal(self, job_id):
        stop = getattr(self, "stop", None)
        requested = getattr(self, "requested_stop", None)
        if (stop is not None and stop.is_set()) or (job_id == getattr(self, "active_job_id", None)
                                                  and requested is not None and requested.is_set()):
            raise ScanInterrupted()

    def _failure(self, job_id, library_id, path, stage, error):
        with connect(self.service.database) as connection:
            connection.execute("INSERT INTO scan_failures(library_id,path,error_code,error_message,created_at) VALUES(?,?,?,?,?)",
                               (library_id, str(path), stage, str(error)[:1024], now()))
            connection.execute("UPDATE ai_jobs SET error=?,updated_at=? WHERE id=?", (str(error)[:1024], now(), job_id))
        self.progress.error(stage, path, error)

    def _stat_source(self, path):
        pool = getattr(self, '_source_io', None)
        if pool is None or not network_path(path):
            return Path(path).stat()
        def checkpoint():
            deadline = getattr(self, '_flush_deadline', None)
            if deadline is None:
                self._check_signal(self.active_job_id)
            elif self.stop.is_set() or time.monotonic() >= deadline:
                raise ScanInterrupted()
        values = pool.request('stat', {'path': str(path)}, checkpoint)
        return SimpleNamespace(st_size=values[0], st_mtime_ns=values[1], st_mode=values[2])

    @contextmanager
    def _commit_grace(self):
        previous = getattr(self, '_flush_deadline', None)
        self._flush_deadline = time.monotonic() + 2
        try:
            yield
        finally:
            self._flush_deadline = previous

    def _prepare_source(self, library_id, path, checkpoint, snapshot):
        pool = getattr(self, '_source_io', None)
        if pool is None or not network_path(path):
            return prepare_file(self.service.database, library_id, path, read_metadata, checkpoint, existing_snapshot=snapshot)
        result = pool.request('prepare', {'path': str(path), 'libraryId': library_id, 'snapshot': snapshot}, checkpoint)
        result['path'] = Path(result['path'])
        if 'before' in result:
            result['before'] = tuple(result['before'])
        result['_stat_reader'] = lambda: self._stat_source(path)
        return result

    def _walk_source(self, root, errors, checkpoint):
        pool = getattr(self, '_source_io', None)
        if pool is None or not network_path(root):
            yield from os.walk(root, followlinks=False, onerror=errors.append)
            return
        pending = [Path(root)]
        while pending:
            checkpoint()
            parent = pending.pop()
            try:
                entries = pool.request('scandir', {'path': str(parent)}, checkpoint)
            except OSError as error:
                errors.append(error)
                continue
            directories = [name for name, directory, symlink in entries
                           if directory and not symlink and not is_reserved_audio_directory(name)]
            names = [name for name, directory, symlink in entries if not directory]
            yield str(parent), directories, names
            pending.extend(parent / name for name in reversed(directories))

    def _scan_batch(self, library_id, paths, job_id, prepared_results=None):
        if prepared_results is None:
            self._yield_to_search(job_id)
        snapshot = load_metadata_snapshot(self.service.database, paths) if prepared_results is None else None
        pending = []
        last_flush = time.monotonic()

        def flush():
            nonlocal last_flush
            if not pending:
                return
            committed = []
            rejected = []
            with connect(self.service.database) as connection:
                connection.execute('BEGIN')
                for prepared in pending:
                    connection.execute('SAVEPOINT metadata_file')
                    try:
                        file_id = persist_file(connection, library_id, prepared)
                    except (OSError, ValueError) as error:
                        connection.execute('ROLLBACK TO metadata_file')
                        if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.ENOMEM, errno.EMFILE, errno.ENFILE):
                            raise
                        rejected.append((prepared['path'], error))
                    else:
                        committed.append((prepared, file_id))
                    finally:
                        connection.execute('RELEASE metadata_file')
                inserted = sum(int(prepared.get('inserted', False)) for prepared, file_id in committed if file_id is not None)
                if inserted:
                    connection.execute('UPDATE libraries SET file_count=file_count+?,updated_at=? WHERE id=?', (inserted, now(), library_id))
            pending.clear()
            for path, error in rejected:
                self.blocked_paths.add(str(path))
                self._failure(job_id, library_id, path, 'metadata', error)
                self.progress.value['metadata']['processed'] += 1
                self.progress.value['metadata']['failed'] += 1
            for prepared, file_id in committed:
                counts = self.progress.value['metadata']
                if file_id is None:
                    self.blocked_paths.add(str(prepared['path']))
                    self._failure(job_id, library_id, prepared['path'], 'metadata', '文件已属于其他素材库，未重复导入')
                    counts['processed'] += 1
                    counts['failed'] += 1
                    continue
                extraction = prepared['extraction']
                if prepared['error']:
                    self._failure(job_id, library_id, prepared['path'], 'metadata', prepared['error'])
                counts['processed'] += 1
                counts[extraction['state']] += 1
                counts['reused'] += int(prepared['reused'])
                for field in ('description', 'keywords'):
                    counts[field] += int(bool(extraction.get('fields', {}).get(field)))
            self.progress.committed()
            last_flush = time.monotonic()

        def prepare(path, check_cancel):
            return self._prepare_source(library_id, path, check_cancel, snapshot[str(path)])

        preparation_context = (MetadataPrefetch(paths, prepare, lambda: self._check_signal(job_id), workers=metadata_workers(paths))
                               if prepared_results is None else nullcontext(prepared_results))
        with preparation_context as preparations:
            for path, future in preparations:
                counts = self.progress.value["metadata"]
                try:
                    if prepared_results is None:
                        self._yield_to_search(job_id)
                    self.progress.stage("metadata", path)
                    pending.append(future.result())
                    self._yield_to_search(job_id)
                except ScanInterrupted:
                    with self._commit_grace():
                        flush()
                    raise
                except (MemoryError, sqlite3.Error):
                    raise
                except Exception as error:
                    self.blocked_paths.add(str(path))
                    self._failure(job_id, library_id, path, "metadata", error)
                    counts["processed"] += 1
                    counts["failed"] += 1
                    self.progress.save()
                    continue
                if len(pending) >= 16 or time.monotonic() - last_flush >= .5:
                    flush()
        flush()
        with connect(self.service.database) as connection:
            count = connection.execute("SELECT file_count FROM libraries WHERE id=?", (library_id,)).fetchone()[0]
            connection.execute("UPDATE ai_jobs SET total=?,current_path=?,updated_at=? WHERE library_id=? AND state='scanning'", (count, str(paths[-1]) if paths else '', now(), library_id))

    def _commit_vectors(self, library_id, records, model_hashes):
        if not records:
            return
        generation_id = str(uuid.uuid4())
        directory = self.service.data_root / "libraries" / library_id / "generations" / generation_id
        if not directory.resolve().is_relative_to((self.service.data_root / "libraries").resolve()):
            raise ValueError("Generation directory escapes the owned library data")
        directory.mkdir(parents=True)
        try:
            self._write_generation(library_id, records, model_hashes, generation_id, directory)
        except BaseException:
            published = True
            try:
                with connect(self.service.database) as connection:
                    published = connection.execute("SELECT 1 FROM vector_generations WHERE id=?", (generation_id,)).fetchone() is not None
            except Exception:
                pass
            if not published:
                for name in ("vectors.bin", "local_ids.json", "manifest.json"):
                    (directory / name).unlink(missing_ok=True)
                directory.rmdir()
            raise

    def _write_generation(self, library_id, records, model_hashes, generation_id, directory):
        matrix_path = directory / "vectors.bin"
        matrix = np.asarray([record[1] for record in records], dtype="<f4").reshape(-1, 512)
        with matrix_path.open("wb") as stream:
            stream.write(matrix.tobytes())
            stream.flush()
            os.fsync(stream.fileno())
        validate_matrix(matrix_path, len(records))
        ids_path = directory / "local_ids.json"
        ids_path.write_text(json.dumps([record[0] for record in records]))
        (directory / "manifest.json").write_text(json.dumps({"embeddingSpaceId": SPACE, "dimension": 512,
            "preprocessingVersion": PREPROCESSING, "rowCount": len(records), "modelHashes": model_hashes}), encoding="utf-8")
        with connect(self.service.database) as connection:
            connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at,activated_at) VALUES(?,?,?,512,'active',?,?,?,?,?)",
                (generation_id, library_id, SPACE, len(records), str(matrix_path), str(ids_path), now(), now()))
            for row_index, (file_id, embedding, classification, before) in enumerate(records):
                current = connection.execute("SELECT path,size_bytes,modified_ns FROM audio_files WHERE id=?", (file_id,)).fetchone()
                if current is None or (current["size_bytes"], current["modified_ns"]) != before:
                    raise VectorSourceUnavailable(file_id, current["path"] if current else str(file_id), "素材索引在编码期间发生变化，跳过此文件")
                path = current["path"]
                try:
                    stat = self._stat_source(path)
                except OSError as error:
                    raise VectorSourceUnavailable(file_id, path, str(error)) from error
                if (stat.st_size, stat.st_mtime_ns) != before:
                    raise VectorSourceUnavailable(file_id, path, "音频在编码期间发生变化，跳过此文件")
                connection.execute("DELETE FROM vector_rows WHERE file_id=?", (file_id,))
                connection.execute("INSERT INTO vector_rows VALUES(?,?,?)", (generation_id, row_index, file_id))
                if classification:
                    self._save_classification(connection, file_id, classification)
                connection.execute("INSERT OR REPLACE INTO component_state(audio_file_id,component,state,version) VALUES(?,'clap','complete',?)", (file_id, PREPROCESSING))

    def _save_classification(self, connection, file_id, classification):
        previous = connection.execute("SELECT * FROM audio_details WHERE file_id=?", (file_id,)).fetchone()
        details = dict(previous) if previous else {}
        top = classification[0]
        details.update(ucs_catid=top["catid"], ucs_category=top["category_en"], ucs_subcategory=top["subcategory_en"], ucs_confidence=top["confidence"])
        metadata = metadata_dict(details.get("metadata_json"))
        metadata["ucs_classifier"] = classification
        details["metadata_json"] = json.dumps(metadata, ensure_ascii=False)
        put_details(connection, file_id, details)
        connection.execute("INSERT OR REPLACE INTO component_state(audio_file_id,component,state,version) VALUES(?,'ucs','complete','ucs-v1')", (file_id,))

    def _flush_vectors(self, job_id, library_id, records, hashes):
        if not records:
            return
        self.progress.stage("saving", force=True)
        while records:
            try:
                self._commit_vectors(library_id, records, hashes)
                break
            except VectorSourceUnavailable as error:
                rejected = next(record for record in records if record[0] == error.file_id)
                records[:] = [record for record in records if record[0] != error.file_id]
                self._vector_failure(job_id, library_id, error.path, error, ucs_failed=rejected[2] is None)
        if not records:
            self.progress.save(force=True)
            return
        with connect(self.service.database) as connection:
            connection.execute("UPDATE ai_jobs SET completed=completed+?,updated_at=? WHERE id=?", (len(records), now(), job_id))
        self.progress.value["vectors"]["written"] += len(records)
        self.progress.value["vectors"]["processed"] += len(records)
        classified = sum(bool(record[2]) for record in records)
        self.progress.value["ucs"]["written"] += classified
        self.progress.value["ucs"]["processed"] += classified
        self.progress.committed()
        records.clear()
        maintenance = getattr(self, "maintenance", None)
        if maintenance is None:
            from .index_maintenance import IncrementalMaintenance
            maintenance = self.maintenance = IncrementalMaintenance(self.service.database, self.service.data_root)
        result = maintenance.step(library_id, lambda: self._yield_to_search(job_id), cancel_check=lambda: self._check_signal(job_id))
        self.progress.value["maintenance"] = dict(maintenance.last_status.get(library_id, result))
        self.progress.save()

    def _vector_failure(self, job_id, library_id, path, error, *, ucs_failed=False):
        self._failure(job_id, library_id, path, "vectors", error)
        for stage in (("vectors",) if ucs_failed else ("vectors", "ucs")):
            self.progress.value[stage]["failed"] += 1
            self.progress.value[stage]["processed"] += 1
        with connect(self.service.database) as connection:
            connection.execute("UPDATE ai_jobs SET failed=failed+1 WHERE id=?", (job_id,))
        self.progress.save()

    def _discover(self, job_id, library_id, root):
        self._begin_discovery(job_id, library_id, root)
        paths = []
        seen = set()
        errors = []
        for parent, directories, names in self._walk_source(root, errors, lambda: self._check_signal(job_id)):
            directories[:] = [name for name in directories if not is_reserved_audio_directory(name)
                              and (network_path(root) or not (Path(parent) / name).is_symlink())]
            self._yield_to_search(job_id)
            for name in names:
                self._yield_to_search(job_id)
                path = Path(parent) / name
                if is_reserved_audio_filename(name) or path.suffix.lower() not in EXTENSIONS:
                    continue
                paths.append(path)
                seen.add(str(path))
                self.progress.value["discovered"] += 1
                self.progress.stage("discover", path)
                if len(paths) >= 32:
                    self._scan_batch(library_id, paths, job_id)
                    paths.clear()
        self._scan_batch(library_id, paths, job_id)
        self._finish_discovery(job_id, library_id, root, seen, errors)

    def _begin_discovery(self, job_id, library_id, root):
        if not stat_module.S_ISDIR(self._stat_source(root).st_mode):
            raise FileNotFoundError("素材库暂时离线；保留原索引")
        self._yield_to_search(job_id)
        with connect(self.service.database) as connection:
            count = connection.execute('SELECT count(*) FROM audio_files WHERE library_id=?', (library_id,)).fetchone()[0]
            connection.execute('UPDATE libraries SET file_count=? WHERE id=?', (count, library_id))

    def _finish_discovery(self, job_id, library_id, root, seen, errors):
        self._check(job_id)
        root_available = stat_module.S_ISDIR(self._stat_source(root).st_mode)
        if not root_available:
            raise FileNotFoundError("素材库在扫描期间离线，未清除旧索引")
        with connect(self.service.database) as connection:
            if not errors:
                missing = [(row[0],) for row in connection.execute("SELECT id,path FROM audio_files WHERE library_id=? AND available=1", (library_id,)) if row[1] not in seen]
                connection.executemany("UPDATE audio_files SET available=0 WHERE id=?", missing)
            count = connection.execute("SELECT count(*) FROM audio_files WHERE library_id=?", (library_id,)).fetchone()[0]
            connection.execute("UPDATE libraries SET file_count=?,updated_at=? WHERE id=?", (count, now(), library_id))
        for error in errors:
            self._failure(job_id, library_id, error.filename or root, "walk", error)
        self.progress.value["discoveryPartial"] = bool(errors)
        self.progress.value["discoveryComplete"] = True
        self.progress.value["metadata"]["total"] = self.progress.value["discovered"]
        self.progress.committed()

    def _pending(self, library_id, paths=None, accumulate=False):
        names = tuple(map(str, paths)) if paths is not None else None
        if names == ():
            return [], []
        placeholders = ','.join('?' for name in names) if names is not None else ''
        vector_filter = f' AND r.file_id IN (SELECT id FROM audio_files WHERE path IN ({placeholders}))' if names is not None else ''
        file_filter = f' AND a.path IN ({placeholders})' if names is not None else ''
        parameters = (*names, library_id, *names) if names is not None else (library_id,)
        file_table = 'audio_files a INDEXED BY sqlite_autoindex_audio_files_1' if names is not None else 'audio_files a'
        with connect(self.service.database) as connection:
            rows = [dict(row) for row in connection.execute("SELECT a.id,a.path,a.size_bytes,a.modified_ns,d.duration_ms,d.ucs_catid,d.source_id,c.state AS ucs_state,v.generation_id,v.row_index,v.matrix_path,v.row_count "
                f"FROM {file_table} LEFT JOIN audio_details d ON d.file_id=a.id LEFT JOIN "
                f"(SELECT r.file_id,r.generation_id,r.row_index,g.matrix_path,g.row_count FROM vector_rows r JOIN vector_generations g ON g.id=r.generation_id WHERE g.state='active'{vector_filter}) v ON v.file_id=a.id "
                "LEFT JOIN component_state c ON c.audio_file_id=a.id AND c.component='ucs' "
                f"WHERE a.library_id=? AND a.available=1{file_filter} ORDER BY a.id", parameters)]
        blocked = [row for row in rows if row["path"] in self.blocked_paths]
        for row in blocked:
            try:
                self._validate_source(row, self._stat_source(row['path']))
            except (OSError, SourceChanged):
                pass
        eligible = [row for row in rows if row["path"] not in self.blocked_paths]
        validity = self._pipeline_validity if accumulate else {}
        for row in eligible:
            generation = row["generation_id"]
            if generation is None:
                continue
            if generation not in validity:
                self._yield_to_search(self.progress.value["jobId"])
                try:
                    validate_matrix(Path(row["matrix_path"]), row["row_count"])
                    validity[generation] = True
                except (OSError, ValueError):
                    validity[generation] = False
            if not validity[generation] or not 0 <= row["row_index"] < row["row_count"]:
                with connect(self.service.database) as connection:
                    connection.execute("DELETE FROM vector_rows WHERE file_id=? AND generation_id=?", (row["id"], generation))
                    connection.execute("DELETE FROM component_state WHERE audio_file_id=? AND component='clap'", (row["id"],))
                row["generation_id"] = None
                self.progress.committed()
        pending = [row for row in eligible if row["generation_id"] is None]
        ucs_only = [row for row in eligible if row["generation_id"] is not None and not (row["ucs_catid"] and (row["ucs_state"] == "complete" or row["source_id"] is not None))]
        vector_reused = len(eligible) - len(pending)
        ucs_reused = vector_reused - len(ucs_only)
        for stage, reused in (("vectors", vector_reused), ("ucs", ucs_reused)):
            counts = {'total': len(rows), 'reused': reused, 'processed': reused + len(blocked), 'failed': len(blocked)}
            if accumulate:
                for field, value in counts.items():
                    self.progress.value[stage][field] += value
            else:
                self.progress.value[stage].update(counts)
        self.progress.value["indexPlanReady"] = not accumulate
        return pending, ucs_only

    def _prepare_scan_batch(self, library_id, paths, check_cancel):
        snapshot = load_metadata_snapshot(self.service.database, paths)
        results = []

        def prepare(path, checkpoint):
            return self._prepare_source(library_id, path, checkpoint, snapshot[str(path)])

        with MetadataPrefetch(paths, prepare, check_cancel, workers=metadata_workers(paths)) as preparations:
            for path, future in preparations:
                ready = Future()
                try:
                    ready.set_result(future.result())
                except (ScanInterrupted, MemoryError, sqlite3.Error) as error:
                    return paths, results, error
                except Exception as error:
                    ready.set_exception(error)
                results.append((path, ready))
        return paths, results, None

    def _stream(self, job_id, library_id, root):
        from .prepared_batches import PreparedBatches, directory_batches
        self._begin_discovery(job_id, library_id, root)
        self._pipeline_validity = {}
        seen = set()
        errors = []
        planned = 0
        with connect(self.service.database) as connection:
            connection.execute("UPDATE ai_jobs SET state='indexing',total=0,completed=0,failed=0,updated_at=? WHERE id=? AND state='scanning'", (now(), job_id))

        def index_paths(paths):
            nonlocal planned
            pending, ucs_only = self._pending(library_id, paths=paths, accumulate=True)
            planned += len(pending)
            with connect(self.service.database) as connection:
                connection.execute('UPDATE ai_jobs SET total=? WHERE id=?', (planned, job_id))
            self._index(job_id, library_id, pending, ucs_only)

        batch_size = max(32, min(256, int(os.environ.get('SFX_SCAN_PIPELINE_BATCH', '32'))))
        batches = lambda checkpoint: directory_batches(root, EXTENSIONS, errors, checkpoint, batch_size,
                                                       walker=lambda: self._walk_source(root, errors, checkpoint))
        with PreparedBatches(batches, lambda paths, checkpoint: self._prepare_scan_batch(library_id, paths, checkpoint), lambda: self._check_signal(job_id)) as prepared:
            for paths, results, error in prepared:
                seen.update(map(str, paths))
                self.progress.value['discovered'] += len(paths)
                self._scan_batch(library_id, paths, job_id, prepared_results=results)
                if error is not None:
                    raise error
                index_paths(paths)
        self._finish_discovery(job_id, library_id, root, seen, errors)
        if errors:
            with connect(self.service.database) as connection:
                remaining = [row[0] for row in connection.execute('SELECT path FROM audio_files WHERE library_id=? AND available=1 ORDER BY id', (library_id,)) if row[0] not in seen]
            for offset in range(0, len(remaining), 32):
                index_paths(remaining[offset:offset + 32])
        self.progress.value['indexPlanReady'] = True
        self.progress.committed()

    def _load_existing_vector(self, row):
        path = Path(row["matrix_path"])
        if not path.is_file() or path.stat().st_size != row["row_count"] * 512 * 4 or not 0 <= row["row_index"] < row["row_count"]:
            raise ValueError("已有语义向量文件不完整，未标记分类成功")
        with path.open("rb") as stream:
            stream.seek(row["row_index"] * 512 * 4)
            vector = np.frombuffer(stream.read(512 * 4), dtype="<f4").copy()
        if vector.shape != (512,) or not np.isfinite(vector).all() or not .98 <= np.linalg.norm(vector) <= 1.02:
            raise ValueError("已有向量数据无效")
        return vector

    def _validate_source(self, row, stat):
        if (row["size_bytes"], row["modified_ns"]) == (stat.st_size, stat.st_mtime_ns):
            return
        with connect(self.service.database) as connection:
            current = connection.execute("SELECT size_bytes,modified_ns FROM audio_files WHERE id=?", (row["id"],)).fetchone()
            if current and tuple(current) == (row["size_bytes"], row["modified_ns"]):
                connection.execute("DELETE FROM vector_rows WHERE file_id=?", (row["id"],))
                connection.execute("DELETE FROM component_state WHERE audio_file_id=? AND component IN ('clap','ucs')", (row["id"],))
                previous = connection.execute("SELECT * FROM audio_details WHERE file_id=?", (row["id"],)).fetchone()
                if previous:
                    details = dict(previous)
                    details.update(ucs_catid="", ucs_category="", ucs_subcategory="", ucs_confidence=None)
                    metadata = metadata_dict(details.get("metadata_json"))
                    metadata.pop("ucs_classifier", None)
                    details["metadata_json"] = json.dumps(metadata, ensure_ascii=False)
                    put_details(connection, row["id"], details)
        self.progress.committed()
        raise SourceChanged("文件在扫描后发生变化，旧向量已失效，请重试")

    def _background_check(self, job_id):
        self._check_signal(job_id)
        previous = getattr(self, '_background_state_check', None)
        stamp = time.monotonic()
        if previous is None or previous[0] != job_id or stamp - previous[1] >= .05:
            self._check(job_id)
            self._background_state_check = (job_id, time.monotonic())

    def _yield_to_search(self, job_id):
        priority = getattr(self.service, "search_priority", None)
        if priority is not None:
            priority.wait(lambda: self._background_check(job_id))
        else:
            self._background_check(job_id)

    def _index(self, job_id, library_id, pending, ucs_only):
        if not pending and not ucs_only:
            return
        from .scan_commit_policy import vector_commit_size
        commit_size = vector_commit_size(row['path'] for row in pending)
        self._yield_to_search(job_id)
        self.progress.stage("models", force=True)
        from .desktop_store import verify_models
        from .desktop_service import model_lock
        with model_lock(self.service._model_lock):
            self._check(job_id)
            if self.service.model_hashes is None:
                from .model_restart import verify_models_cached
                cache = getattr(self.service, 'model_verification_restart', None)
                self.service.model_hashes = (verify_models_cached(self.service.model_root, cache, verify_models)
                                             if cache is not None else verify_models(self.service.model_root))
            hashes = self.service.model_hashes
        self._yield_to_search(job_id)
        model_key = (str(self.service.model_root), tuple(sorted(hashes.items())))
        if getattr(self, '_scan_model_key', None) != model_key:
            self._scan_runtime = None
            self._scan_ucs = None
            self._scan_model_key = model_key
        if pending and self._scan_runtime is None:
            from .gpu_components import scan_audio_workers
            self._scan_runtime = ClapRuntime(self.service.model_root, intra_op_threads=2, audio_window_workers=4)
            self._scan_runtime.scan_group_workers = scan_audio_workers()
        runtime = self._scan_runtime if pending else None
        if runtime is not None:
            runtime.source_io = getattr(self, '_source_io', None)
            from .gpu_components import long_audio_batch, scan_window_workers
            runtime.scan_long_audio_prefetch = long_audio_batch(pending)
            runtime.audio_window_workers = scan_window_workers((row['path'] for row in pending), runtime.scan_group_workers)
            runtime.background_checkpoint = lambda: self._yield_to_search(job_id)
            runtime.audio_check_cancel = lambda: self._check_signal(job_id)
        self._yield_to_search(job_id)
        if self._scan_ucs is None:
            self._scan_ucs = UCSModels(self.service.model_root, providers=["CPUExecutionProvider"])
        ucs = self._scan_ucs
        records = []
        prefetch = runtime.start_audio_prefetch([row['path'] for row in pending]) if pending and hasattr(runtime, 'start_audio_prefetch') else None
        groups = None
        try:
            if (prefetch is not None and getattr(runtime, 'audio_window_workers', 1) > 1
                    and getattr(runtime, 'scan_short_groups', True)
                    and 'CUDAExecutionProvider' in runtime.audio_session.get_providers()):
                from .scan_embedding_groups import ScanEmbeddingGroups
                groups = ScanEmbeddingGroups(runtime, pending, lambda: self._yield_to_search(job_id),
                                             (ScanInterrupted, MemoryError, sqlite3.Error))
            for row in pending:
                self._yield_to_search(job_id)
                self._check(job_id)
                self.progress.stage("vectors", row["path"])
                try:
                    stat = self._stat_source(row['path'])
                    self._validate_source(row, stat)
                    before = (stat.st_size, stat.st_mtime_ns)
                    vector = (groups.get(row) if groups is not None else runtime.embed_audio(row["path"]))[0]
                    if vector.shape != (512,) or not np.isfinite(vector).all() or not .98 <= np.linalg.norm(vector) <= 1.02:
                        raise ValueError("音频模型返回了无效向量，跳过此文件")
                    after = self._stat_source(row['path'])
                    self._validate_source(row, after)
                    if before != (after.st_size, after.st_mtime_ns):
                        raise ValueError("文件在语义编码期间发生变化")
                except (ScanInterrupted, MemoryError, sqlite3.Error):
                    raise
                except Exception as error:
                    if prefetch is not None:
                        prefetch.discard(row['path'])
                    self._vector_failure(job_id, library_id, row["path"], error)
                    continue
                classification = None
                self._yield_to_search(job_id)
                self.progress.stage("ucs", row["path"])
                try:
                    classification = ucs.classify(vector, top_k=5)[0]
                    if not classification:
                        raise ValueError("UCS模型未返回分类")
                except (ScanInterrupted, MemoryError, sqlite3.Error):
                    raise
                except Exception as error:
                    self._failure(job_id, library_id, row["path"], "ucs", error)
                    self.progress.value["ucs"]["failed"] += 1
                    self.progress.value["ucs"]["processed"] += 1
                records.append((row["id"], vector, classification, before))
                self._yield_to_search(job_id)
                if len(records) >= commit_size:
                    self._flush_vectors(job_id, library_id, records, hashes)
            self._flush_vectors(job_id, library_id, records, hashes)
        except ScanInterrupted:
            with self._commit_grace():
                self._flush_vectors(job_id, library_id, records, hashes)
            raise
        finally:
            if groups is not None:
                groups.cache.clear()
            if prefetch is not None:
                prefetch.close()
                runtime._audio_prefetch = None
        for row in ucs_only:
            self._yield_to_search(job_id)
            self._check(job_id)
            self.progress.stage("ucs", row["path"])
            try:
                before = self._stat_source(row['path'])
                self._validate_source(row, before)
                vector = self._load_existing_vector(row)
                self._yield_to_search(job_id)
                classification = ucs.classify(vector, top_k=5)[0]
                self._yield_to_search(job_id)
                if not classification:
                    raise ValueError("UCS模型未返回分类")
                after = self._stat_source(row['path'])
                self._validate_source(row, after)
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise ValueError("源文件在UCS分类期间发生变化")
                with connect(self.service.database) as connection:
                    current = connection.execute("SELECT 1 FROM vector_rows WHERE file_id=? AND generation_id=? AND row_index=?", (row["id"], row["generation_id"], row["row_index"])).fetchone()
                    if current is None:
                        raise ValueError("分类期间语义向量已更换，请重试")
                    self._save_classification(connection, row["id"], classification)
                self.progress.value["ucs"]["written"] += 1
                self.progress.value["ucs"]["processed"] += 1
                self.progress.committed()
            except (ScanInterrupted, MemoryError, sqlite3.Error):
                raise
            except Exception as error:
                self._failure(job_id, library_id, row["path"], "ucs", error)
                self.progress.value["ucs"]["failed"] += 1
                self.progress.value["ucs"]["processed"] += 1
                if isinstance(error, SourceChanged):
                    self.progress.value["vectors"]["reused"] -= 1
                    self.progress.value["vectors"]["failed"] += 1

    def _prepare_list_index(self, job_id):
        if os.environ.get('SFX_PREPARE_MATERIAL_RECORDS', '0') != '1':
            return
        from .search_tree import catalog_read
        self.progress.stage('saving', force=True)
        try:
            with catalog_read(self.service.database) as connection:
                self.service.material_records.prepare(connection, checkpoint=lambda: self._yield_to_search(job_id))
        except ScanInterrupted:
            raise
        except Exception:
            logging.getLogger(__name__).warning('Optional material-list preparation failed; keeping SQL fallback', exc_info=True)

    def _run(self, job_id, library_id, root):
        self._background_state_check = None
        self.blocked_paths.clear()
        self._source_io = SourceIOPool() if network_path(root) else None
        try:
            if os.environ.get('SFX_SCAN_REUSE_STATE_READER', '1') == '1':
                self._open_state_reader()
            if os.environ.get('SFX_SCAN_PIPELINE', '0') != '1':
                self._discover(job_id, library_id, root)
                pending, ucs_only = self._pending(library_id)
                with connect(self.service.database) as connection:
                    connection.execute("UPDATE ai_jobs SET state='indexing',total=?,completed=0,failed=0,updated_at=? WHERE id=? AND state='scanning'", (len(pending), now(), job_id))
                self._check(job_id)
                self._index(job_id, library_id, pending, ucs_only)
            else:
                self._stream(job_id, library_id, root)
            self._check(job_id)
            self._prepare_list_index(job_id)
            self._check(job_id)
            with connect(self.service.database) as connection:
                connection.execute("UPDATE ai_jobs SET state='completed',current_path='',updated_at=? WHERE id=? AND state='indexing'", (now(), job_id))
                connection.execute("UPDATE libraries SET status='ready',updated_at=? WHERE id=?", (now(), library_id))
            self.progress.stage("completed", "", force=True)
        except ScanInterrupted:
            pass
        except Exception as error:
            with connect(self.service.database) as connection:
                connection.execute("UPDATE ai_jobs SET state='failed',error=?,updated_at=? WHERE id=?", (str(error)[:1024], now(), job_id))
                connection.execute("UPDATE libraries SET status='failed',updated_at=? WHERE id=?", (now(), library_id))
            self.progress.error(self.progress.value["stage"], root, error)
        finally:
            if self._source_io is not None:
                self._source_io.close()
                runtime = getattr(self, '_scan_runtime', None)
                if runtime is not None and getattr(runtime, 'source_io', None) is self._source_io:
                    runtime.source_io = None
                self._source_io = None
            self._close_state_reader()
            cancelled = getattr(self, "active_job_id", None) == job_id and getattr(self, "requested_action", None) == "cancel"
            with connect(self.service.database) as connection:
                connection.execute("UPDATE ai_jobs SET state=CASE WHEN state='cancelling' OR ? THEN 'cancelled' ELSE 'paused' END,updated_at=? WHERE id=? AND state IN ('scanning','indexing','pausing','cancelling')", (cancelled, now(), job_id))
                state = connection.execute("SELECT state FROM ai_jobs WHERE id=?", (job_id,)).fetchone()[0]
                if state != "completed":
                    connection.execute("UPDATE libraries SET status=?,updated_at=? WHERE id=?", (state, now(), library_id))
            self.progress.stage(state, force=True)

import json
import re
import uuid
from pathlib import Path

from .desktop_store import connect, now, _managed_generation_file, _relocated_generation_paths
from .library_workspaces import LibraryWorkspaces, SETTINGS_KEY
from .request_context import checkpoint, commit_action


def cleanup_receipts(library_id, generations):
    receipts = []
    payload = dict(version=1, libraryId=library_id, generations=[])
    for generation in generations:
        entry = {field: generation[field] for field in ('id', 'matrix_path', 'ids_path')}
        payload['generations'].append(entry)
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded.encode('utf8')) > 262144:
            payload['generations'].pop()
            if not payload['generations']:
                raise ValueError('索引清理记录过大，未移除音效库')
            receipts.append(json.dumps(payload, ensure_ascii=False))
            payload['generations'] = [entry]
            if len(json.dumps(payload, ensure_ascii=False).encode('utf8')) > 262144:
                raise ValueError('索引清理记录过大，未移除音效库')
    if payload['generations']:
        receipts.append(json.dumps(payload, ensure_ascii=False))
    return receipts


def retry_cleanup(database, data_root, key=None):
    warnings = []
    with connect(database) as connection:
        connection.execute('BEGIN IMMEDIATE')
        receipts = connection.execute("SELECT key,value_json FROM app_settings WHERE key GLOB 'removed_library_cleanup:*'").fetchall()
        for receipt_key, raw in receipts:
            if key is not None and key != receipt_key and not receipt_key.startswith(key + ':'):
                continue
            errors = []
            try:
                if len(raw) > 1_048_576:
                    raise ValueError('清理记录过大')
                payload = json.loads(raw)
                library_id = payload['libraryId']
                if not isinstance(library_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', library_id):
                    raise ValueError('清理记录的素材库标识无效')
                if payload['version'] != 1 or connection.execute('SELECT 1 FROM libraries WHERE id=?', (library_id,)).fetchone():
                    raise ValueError('音效库身份已改变，保留磁盘缓存')
                for generation in payload['generations']:
                    try:
                        paths = _relocated_generation_paths(data_root, library_id, generation['id'],
                                                            generation['matrix_path'], generation['ids_path'])
                        if paths is None:
                            raise ValueError('不是本库托管索引，未删除外部文件')
                        matrix, ids = paths
                        if connection.execute('SELECT 1 FROM vector_generations WHERE id=? OR matrix_path=? OR ids_path=?',
                                              (generation['id'], str(matrix), str(ids))).fetchone():
                            raise ValueError('索引仍属于现有音效库，保留磁盘缓存')
                        directory = matrix.parent
                        for name in ('vectors.bin', 'local_ids.json', 'soundseeker.db', 'ids.txt', 'meta.json', 'manifest.json'):
                            path = directory / name
                            if not path.exists() and not path.is_symlink():
                                continue
                            _managed_generation_file(path)
                            if not path.resolve().is_relative_to(Path(data_root).resolve() / 'libraries'):
                                raise ValueError('索引路径超出托管目录')
                            path.unlink()
                    except (OSError, ValueError, TypeError, KeyError) as error:
                        errors.append(str(error))
            except (ValueError, TypeError, KeyError) as error:
                errors.append(str(error))
            if errors:
                warnings.extend(f'库记录已移除；部分索引缓存未清理，下次启动重试：{error}' for error in errors)
            else:
                connection.execute('DELETE FROM app_settings WHERE key=?', (receipt_key,))
    return warnings


def remove_library(service, library_id):
    if not isinstance(library_id, str) or not library_id:
        raise ValueError('请选择要移除的音效库')
    with service.jobs.control_lock:
        with connect(service.database) as connection:
            library = connection.execute('SELECT * FROM libraries WHERE id=?', (library_id,)).fetchone()
            if library is None:
                raise ValueError('音效库不存在或已经移除，请刷新列表')
            active = connection.execute('SELECT id FROM ai_jobs WHERE id=? AND library_id=?',
                                        (service.jobs.active_job_id, library_id)).fetchone()
        if active and service.jobs.thread and service.jobs.thread.is_alive():
            service.jobs.requested_action = 'cancel'
            service.jobs.requested_stop.set()
            with connect(service.database) as connection:
                connection.execute("UPDATE ai_jobs SET state='cancelling',updated_at=? WHERE id=?", (now(), active[0]))
            service.jobs.thread.join(timeout=5)
            if service.jobs.thread.is_alive():
                raise ValueError('扫描正在停止，尚未移除音效库；请等任务停止后重试')
        checkpoint()
        if not service.ann_preview.close(timeout_seconds=2):
            raise ValueError('索引缓存正在停止读取，尚未移除音效库；请稍后重试')
        from .ann_preview import AnnPreview
        service.ann_preview = AnnPreview(service.database, service.data_root, service.search_priority)
        receipt_key = 'removed_library_cleanup:' + uuid.uuid4().hex
        with connect(service.database) as connection:
            connection.execute('BEGIN IMMEDIATE')
            state = LibraryWorkspaces._read(connection)
            for group in state['workspaces']:
                group['libraryIds'] = [value for value in group['libraryIds'] if value != library_id]
            generations = [dict(row) for row in connection.execute('SELECT * FROM vector_generations WHERE library_id=?', (library_id,))]
            count = connection.execute('SELECT count(*) FROM audio_files WHERE library_id=?', (library_id,)).fetchone()[0]
            connection.execute('DELETE FROM preview_cache WHERE source_path IN (SELECT path FROM audio_files WHERE library_id=?)', (library_id,))
            connection.execute('UPDATE collections SET revision=revision+1,updated_at=? WHERE id IN (SELECT collection_id FROM playlist_items WHERE file_id IN (SELECT id FROM audio_files WHERE library_id=?))', (now(), library_id))
            connection.execute('DELETE FROM vector_rows WHERE generation_id IN (SELECT id FROM vector_generations WHERE library_id=?)', (library_id,))
            connection.execute('DELETE FROM ai_jobs WHERE library_id=?', (library_id,))
            connection.execute('DELETE FROM path_aliases WHERE library_id=?', (library_id,))
            connection.execute('DELETE FROM libraries WHERE id=?', (library_id,))
            connection.execute('UPDATE app_settings SET value_json=?,updated_at=? WHERE key=?',
                               (json.dumps(state, ensure_ascii=False), now(), SETTINGS_KEY))
            for position, encoded in enumerate(cleanup_receipts(library_id, generations)):
                connection.execute('INSERT INTO app_settings VALUES(?,?,?)', (f'{receipt_key}:{position}', encoded, now()))
            checkpoint()
            commit_action(connection.commit)
        warnings = []
        try:
            service.vector_cache.clear()
            service.catalog_status.clear()
            service.scope_cache.clear()
            service.identity_cache.clear()
            service.material_records.clear()
        except Exception as error:
            warnings.append(f'库记录已移除；缓存刷新未完成：{error}')
        try:
            warnings.extend(retry_cleanup(service.database, service.data_root, receipt_key))
        except Exception as error:
            warnings.append(f'库记录已移除；缓存清理待下次启动重试：{error}')
        return {'removed': True, 'libraryId': library_id, 'removedFiles': count,
                'cleanupWarnings': warnings, 'sourceAudioDeleted': False}

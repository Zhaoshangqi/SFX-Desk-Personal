from __future__ import annotations

import hashlib
from .local_data_path import local_data_path
import json
import ntpath
import os
import time
import uuid
from pathlib import Path

from .desktop_store import connect, now
from .organization import search_options, text
from .studio import validate_project


MAX_BYTES = 64 * 1024 * 1024
FIELDS = {
    "favorites": "file_id note",
    "file_tags": "file_id tag",
    "collections": "id parent_id kind name description position revision updated_at",
    "playlist_items": "collection_id file_id position",
    "library_favorites": "library_id",
    "saved_searches": "name options_json",
    "app_settings": "key value_json updated_at",
    "layer_projects": "id name project_json revision updated_at",
    "effect_presets": "name effects_json updated_at",
    "libraries": "id name root_path",
    "files": "id library_id path size_bytes modified_ns",
}
PERSONAL = tuple(key for key in FIELDS if key not in ("libraries", "files"))


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def checksum(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def comparable(row, field):
    return encoded(parse_json(row[field])) if field.endswith("_json") else row[field]


def unique_object(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError("备份含重复字段")
        output[key] = value
    return output


def parse_json(value):
    try:
        parsed = json.loads(value, object_pairs_hook=unique_object)
        encoded(parsed)
        return parsed
    except (TypeError, ValueError, RecursionError, UnicodeError) as error:
        raise ValueError("备份 JSON 无效或含非有限数值") from error


def integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError("备份包含无效整数")


def path_key(value):
    value = text(value, "引用路径", 32760)
    if not ntpath.isabs(value):
        raise ValueError("备份引用必须为绝对路径")
    return ntpath.normcase(ntpath.normpath(value))


def collection_order(rows):
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("备份集合 ID 重复")
    ordered = []
    siblings = set()
    for row in rows:
        depth, parent, visited = 1, row["parent_id"], {row["id"]}
        while parent is not None:
            if parent in visited or parent not in by_id or by_id[parent]["kind"] != "folder":
                raise ValueError("备份文件夹有循环或无效上级")
            visited.add(parent)
            parent = by_id[parent]["parent_id"]
            depth += 1
            if depth > 32:
                raise ValueError("恢复后文件夹超过 32 层")
        sibling = (row["parent_id"], row["name"].lower())
        if sibling in siblings:
            raise ValueError("备份同级集合重名")
        siblings.add(sibling)
        ordered.append((depth, row["position"], row["id"], row))
    return [item[3] for item in sorted(ordered)]


def validate_payload(payload):
    if not isinstance(payload, dict) or set(payload) != set(FIELDS):
        raise ValueError("备份数据表不匹配")
    for table, fields in FIELDS.items():
        rows = payload[table]
        if not isinstance(rows, list) or len(rows) > 500000:
            raise ValueError("备份记录数量无效")
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(fields.split()):
                raise ValueError(f"备份 {table} 字段无效")
    libraries = {row["id"]: row for row in payload["libraries"]}
    files = {row["id"]: row for row in payload["files"]}
    if len(libraries) != len(payload["libraries"]) or len(files) != len(payload["files"]):
        raise ValueError("备份引用 ID 重复")
    for library in libraries.values():
        text(library["id"], "素材库 ID", 200)
        text(library["name"], "素材库名称", 1000)
        path_key(library["root_path"])
    paths = set()
    for file in files.values():
        integer(file["id"], 1)
        integer(file["size_bytes"])
        integer(file["modified_ns"])
        if file["library_id"] not in libraries or path_key(file["path"]) in paths:
            raise ValueError("备份素材引用重复或缺少所属库")
        paths.add(path_key(file["path"]))
    collection_order(payload["collections"])
    collections = {row["id"]: row for row in payload["collections"]}
    for row in collections.values():
        for field, limit in (("id", 200), ("name", 120), ("description", 2000), ("updated_at", 100)):
            text(row[field], field, limit, empty=field == "description")
        if row["kind"] not in ("folder", "playlist"):
            raise ValueError("备份集合类型无效")
        integer(row["position"])
        integer(row["revision"], 1)
    keys = {
        "favorites": ("file_id",), "file_tags": ("file_id", "tag"), "playlist_items": ("collection_id", "file_id"),
        "library_favorites": ("library_id",), "saved_searches": ("name",), "app_settings": ("key",),
        "layer_projects": ("id",), "effect_presets": ("name",),
    }
    tag_counts, member_counts = {}, {}
    for table, fields in keys.items():
        seen = set()
        for row in payload[table]:
            key = encoded([row[field] for field in fields])
            if key in seen:
                raise ValueError("备份包含重复个人记录")
            seen.add(key)
            if "file_id" in row:
                integer(row["file_id"], 1)
                if row["file_id"] not in files:
                    raise ValueError("备份缺少素材身份信息")
            if table == "favorites":
                text(row["note"], "备注", 2000, empty=True)
            elif table == "file_tags":
                text(row["tag"], "标签", 80)
                tag_counts[row["file_id"]] = tag_counts.get(row["file_id"], 0) + 1
            elif table == "playlist_items":
                if row["collection_id"] not in collections or collections[row["collection_id"]]["kind"] != "playlist":
                    raise ValueError("备份列表引用无效")
                integer(row["position"])
                member_counts[row["collection_id"]] = member_counts.get(row["collection_id"], 0) + 1
            elif table == "library_favorites":
                if row["library_id"] not in libraries:
                    raise ValueError("备份库收藏引用无效")
            elif table == "saved_searches":
                text(row["name"], "搜索名称", 120)
                options = search_options(parse_json(row["options_json"]))
                if options.get("referenceId") is not None and options["referenceId"] not in files:
                    raise ValueError("备份搜索的参考素材缺失")
                if options["filters"].get("libraryId") and options["filters"]["libraryId"] not in libraries:
                    raise ValueError("备份搜索的库引用缺失")
                if options["filters"].get("playlistId") and (options["filters"]["playlistId"] not in collections or collections[options["filters"]["playlistId"]]["kind"] != "playlist"):
                    raise ValueError("备份搜索的列表引用缺失，请整理已删除列表的保存搜索")
            elif table == "layer_projects":
                uuid.UUID(row["id"])
                integer(row["revision"], 1)
                original = parse_json(row["project_json"])
                project = validate_project(original)
                if encoded(project) != encoded(original):
                    raise ValueError("备份分层项目必须是完整规范结构，不能缺字段或使用错误类型")
                if project["name"] != row["name"] or any(layer["fileId"] not in files for layer in project["layers"]):
                    raise ValueError("备份分层项目引用无效")
            elif table == "effect_presets":
                text(row["name"], "预设名称", 100)
                effects = parse_json(row["effects_json"])
                normalized = validate_project({"layers": [{"fileId": 1, "effects": effects}]})["layers"][0]["effects"]
                if encoded(effects) != encoded(normalized):
                    raise ValueError("备份效果预设必须是完整规范结构")
            elif table == "app_settings":
                text(row["key"], "设置名称", 200)
                parse_json(row["value_json"])
            if "updated_at" in row:
                text(row["updated_at"], "修改时间", 100)
    if any(count > 50 for count in tag_counts.values()) or any(count > 20000 for count in member_counts.values()):
        raise ValueError("备份标签或列表数量超过上限")
    return payload


class PersonalBackup:
    def __init__(self, service):
        self.service = service
        self.previews = {}
        with connect(service.database) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS personal_restore_events(token TEXT PRIMARY KEY,result_json TEXT NOT NULL,created_at TEXT NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS personal_revision_highwater(table_name TEXT NOT NULL,id TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(table_name,id))")
            for table in ("collections", "layer_projects"):
                connection.execute(f"INSERT INTO personal_revision_highwater SELECT '{table}',id,revision FROM {table} WHERE 1 ON CONFLICT(table_name,id) DO UPDATE SET revision=max(personal_revision_highwater.revision,excluded.revision)")
                for operation in ("INSERT", "UPDATE", "DELETE"):
                    source = "old" if operation == "DELETE" else "new"
                    timing = "BEFORE" if operation == "DELETE" else "AFTER"
                    connection.execute(f"""CREATE TRIGGER IF NOT EXISTS personal_revision_{table}_{operation}
                        {timing} {operation} ON {table} BEGIN
                        INSERT INTO personal_revision_highwater VALUES('{table}',{source}.id,{source}.revision)
                        ON CONFLICT(table_name,id) DO UPDATE SET revision=max(personal_revision_highwater.revision,excluded.revision);
                        END""")

    def snapshot(self, connection):
        output = {table: [dict(row) for row in connection.execute(f"SELECT {','.join(FIELDS[table].split())} FROM {table} ORDER BY {','.join(FIELDS[table].split())}")] for table in FIELDS if table != "files"}
        references = {row["file_id"] for table in ("favorites", "file_tags", "playlist_items") for row in output[table]}
        for row in output["layer_projects"]:
            references.update(layer["fileId"] for layer in parse_json(row["project_json"])["layers"])
        for row in output["saved_searches"]:
            options = parse_json(row["options_json"])
            if options.get("referenceId") is not None:
                references.add(options["referenceId"])
        output["files"] = []
        ordered = sorted(references)
        for start in range(0, len(ordered), 500):
            selected = ordered[start:start + 500]
            output["files"].extend(dict(row) for row in connection.execute(f"SELECT {','.join(FIELDS['files'].split())} FROM audio_files WHERE id IN ({','.join('?' for _ in selected)}) ORDER BY id", selected))
        return validate_payload(output)

    def publish(self, payload, destination, prefix="personal"):
        target = Path(destination).resolve()
        if not local_data_path(target):
            raise ValueError("备份需要本地绝对路径")
        roots = [library["root_path"] for library in payload["libraries"]]
        with connect(self.service.database) as connection:
            roots.extend(row[0] for row in connection.execute("SELECT replacement_root FROM path_aliases"))
        target_key = path_key(str(target))
        for root in roots:
            try:
                inside_source = ntpath.commonpath((target_key, path_key(root))) == path_key(root)
            except ValueError:
                continue
            if inside_source:
                raise ValueError("请将备份保存到源音频库之外的目录")
        envelope = {"format": "sfx-desk-personal-records", "version": 1, "createdAt": now(), "sha256": checksum(payload), "payload": payload}
        content = encoded(envelope)
        if len(content) > MAX_BYTES:
            raise ValueError("个人记录备份超过 64 MiB 上限")
        target.mkdir(parents=True, exist_ok=True)
        temporary = target / (".backup-" + str(uuid.uuid4()) + ".tmp")
        final = target / (prefix + "-" + str(uuid.uuid4()) + ".sfxbackup")
        try:
            with temporary.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                os.rename(temporary, final)
            else:
                os.link(temporary, final)
            if final.read_bytes() != content:
                raise ValueError("备份写后校验失败")
        finally:
            temporary.unlink(missing_ok=True)
        return {"path": str(final), "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content), "counts": {table: len(payload[table]) for table in PERSONAL}}

    def export(self, destination):
        with connect(self.service.database) as connection:
            connection.execute("BEGIN")
            payload = self.snapshot(connection)
        return self.publish(payload, destination)

    def read(self, path):
        with Path(path).open("rb") as stream:
            content = stream.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError("备份超过 64 MiB 上限")
        envelope = parse_json(content)
        if not isinstance(envelope, dict) or set(envelope) != {"format", "version", "createdAt", "sha256", "payload"} or envelope["format"] != "sfx-desk-personal-records" or type(envelope["version"]) is not int or envelope["version"] != 1:
            raise ValueError("备份格式或版本不支持")
        if checksum(envelope["payload"]) != envelope["sha256"]:
            raise ValueError("备份校验失败，文件可能损坏或被修改")
        try:
            payload = validate_payload(envelope["payload"])
        except (TypeError, KeyError, AttributeError, OverflowError, RecursionError) as error:
            raise ValueError("备份字段或引用类型无效") from error
        return payload, hashlib.sha256(content).hexdigest()

    def plan(self, connection, incoming, mode, library_map):
        current = self.snapshot(connection)
        if mode not in ("merge", "replace") or not isinstance(library_map, dict):
            raise ValueError("恢复方式或素材库映射无效")
        old_libraries = {row["id"]: row for row in incoming["libraries"]}
        new_libraries = {row["id"]: row for row in current["libraries"]}
        if any(not isinstance(key, str) or not isinstance(value, str) or key not in old_libraries or value not in new_libraries for key, value in library_map.items()):
            raise ValueError("素材库映射包含不存在的库")
        mapped_libraries, missing = {}, []
        for source in old_libraries.values():
            matching = [row["id"] for row in new_libraries.values() if path_key(row["root_path"]) == path_key(source["root_path"])]
            mapped_libraries[source["id"]] = library_map.get(source["id"], matching[0] if len(matching) == 1 else None)
        index = {}
        for row in connection.execute("SELECT id,library_id,path,size_bytes,modified_ns FROM audio_files"):
            index.setdefault(path_key(row["path"]), []).append(dict(row))
        mapped_files = {}
        for file in incoming["files"]:
            library_id = mapped_libraries[file["library_id"]]
            target = file["path"]
            if file["library_id"] in library_map:
                original_root = old_libraries[file["library_id"]]["root_path"]
                relative = ntpath.relpath(file["path"], original_root)
                if relative == ".." or relative.startswith("..\\") or ntpath.isabs(relative):
                    raise ValueError("备份素材不在声明的源库内，不能映射")
                target = ntpath.join(new_libraries[library_id]["root_path"], relative)
            matches = [row for row in index.get(path_key(target), []) if row["library_id"] == library_id and row["size_bytes"] == file["size_bytes"] and (not row["modified_ns"] or not file["modified_ns"] or row["modified_ns"] == file["modified_ns"])]
            if len(matches) != 1:
                missing.append({"kind": "file", "path": file["path"], "target": target, "reason": "未入库、路径不匹配或文件大小/时间已变化"})
            else:
                mapped_files[file["id"]] = matches[0]["id"]
        mapping_sources = {}
        for original_id, target_id in mapped_files.items():
            mapping_sources.setdefault(target_id, []).append(original_id)
        colliding = {original_id for originals in mapping_sources.values() if len(originals) > 1 for original_id in originals}
        for file in incoming["files"]:
            if file["id"] in colliding:
                missing.append({"kind": "collision", "path": file["path"], "reason": "素材映射多对一，会合并不同个人记录；请调整库映射"})
        needed_libraries = {row["library_id"] for row in incoming["library_favorites"]}
        for row in incoming["saved_searches"]:
            library_id = parse_json(row["options_json"])["filters"].get("libraryId")
            if library_id:
                needed_libraries.add(library_id)
        for library_id in needed_libraries:
            if mapped_libraries[library_id] is None:
                missing.append({"kind": "library", "path": old_libraries[library_id]["root_path"], "reason": "请映射到已扫描的个人素材库"})
        historical = [dict(row) for row in connection.execute("SELECT table_name,id,revision FROM personal_revision_highwater ORDER BY table_name,id")]
        state = checksum({"current": current, "fileMap": mapped_files, "libraryMap": mapped_libraries, "missing": missing, "versions": historical})
        if missing:
            return current, None, {}, missing, state
        imported = parse_json(encoded(incoming))
        for table in ("favorites", "file_tags", "playlist_items"):
            for row in imported[table]:
                row["file_id"] = mapped_files[row["file_id"]]
        for row in imported["library_favorites"]:
            row["library_id"] = mapped_libraries[row["library_id"]]
        mapped_collections = {}
        merged_collections = {row["id"]: dict(row) for row in current["collections"]} if mode == "merge" else {}
        conflicts = {table: 0 for table in PERSONAL}
        for row in collection_order(imported["collections"]):
            row["parent_id"] = mapped_collections.get(row["parent_id"], row["parent_id"])
            existing = merged_collections.get(row["id"]) or next((item for item in merged_collections.values() if item["parent_id"] == row["parent_id"] and item["name"].lower() == row["name"].lower()), None)
            if existing:
                if existing["kind"] != row["kind"]:
                    raise ValueError("同名或同 ID 的集合类型冲突；请改名整理或明确选择替换恢复")
                mapped_collections[row["id"]] = existing["id"]
                conflicts["collections"] += int(any(existing[key] != row[key] for key in ("parent_id", "name", "description")))
            else:
                mapped_collections[row["id"]] = row["id"]
                merged_collections[row["id"]] = row
        imported["collections"] = list(merged_collections.values())
        for row in imported["playlist_items"]:
            row["collection_id"] = mapped_collections[row["collection_id"]]
        for row in imported["saved_searches"]:
            options = parse_json(row["options_json"])
            if options.get("referenceId"):
                options["referenceId"] = mapped_files[options["referenceId"]]
            filters = options["filters"]
            if filters.get("libraryId"):
                filters["libraryId"] = mapped_libraries[filters["libraryId"]]
            if filters.get("playlistId"):
                filters["playlistId"] = mapped_collections[filters["playlistId"]]
            row["options_json"] = encoded(options).decode()
        for row in imported["layer_projects"]:
            project = parse_json(row["project_json"])
            for layer in project["layers"]:
                layer["fileId"] = mapped_files[layer["fileId"]]
            row["project_json"] = encoded(project).decode()
        result = {table: imported[table] for table in PERSONAL}
        primary = {"favorites": ("file_id",), "file_tags": ("file_id", "tag"), "playlist_items": ("collection_id", "file_id"), "library_favorites": ("library_id",), "saved_searches": ("name",), "app_settings": ("key",), "layer_projects": ("id",), "effect_presets": ("name",)}
        for table, fields in primary.items():
            lookup = {tuple(row[field] for field in fields): row for row in current[table]}
            restored = dict(lookup) if mode == "merge" else {}
            for row in sorted(imported[table], key=lambda item: item.get("position", 0)):
                key = tuple(row[field] for field in fields)
                existing = lookup.get(key)
                conflicts[table] += int(existing is not None and any(comparable(existing, field) != comparable(row, field) for field in row if field not in ("revision", "updated_at")))
                if mode == "replace" or key not in restored:
                    copied = dict(row)
                    if table == "playlist_items" and mode == "merge":
                        copied["position"] = 1 + max((item["position"] for item in restored.values() if item["collection_id"] == row["collection_id"]), default=-1)
                    restored[key] = copied
            result[table] = list(restored.values())
        for table in ("collections", "layer_projects"):
            revisions = {row["id"]: row["revision"] for row in historical if row["table_name"] == table}
            for row in result[table]:
                row["revision"] = max(row["revision"], revisions.get(row["id"], 0)) + 1
                row["updated_at"] = now()
        result["libraries"] = current["libraries"]
        referenced_ids = set(mapped_files.values()) | {file["id"] for file in current["files"]}
        result["files"] = [dict(row) for rows in index.values() for row in rows if row["id"] in referenced_ids]
        validate_payload(result)
        return current, result, conflicts, [], state

    def preview(self, path, mode="merge", library_map=None):
        incoming, fingerprint = self.read(path)
        with connect(self.service.database) as connection:
            connection.execute("BEGIN")
            current, result, conflicts, missing, state = self.plan(connection, incoming, mode, library_map or {})
        token = str(uuid.uuid4())
        self.previews[token] = {"path": str(Path(path).resolve()), "mode": mode, "library_map": library_map or {}, "fingerprint": fingerprint, "state": state, "created": time.monotonic()}
        while len(self.previews) > 8:
            del self.previews[next(iter(self.previews))]
        return {"token": token, "mode": mode, "canRestore": not missing, "missingCount": len(missing), "missing": missing[:100], "conflicts": conflicts,
                "counts": {table: len(incoming[table]) for table in PERSONAL}, "currentCounts": {table: len(current[table]) for table in PERSONAL},
                "libraries": incoming["libraries"], "targetLibraries": current["libraries"]}

    def restore(self, token, confirmed=False):
        text(token, "恢复预览", 100)
        if confirmed is not True:
            raise ValueError("请先预览并明确确认恢复")
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            applied = connection.execute("SELECT result_json FROM personal_restore_events WHERE token=?", (token,)).fetchone()
            if applied:
                return {**parse_json(applied[0]), "alreadyApplied": True}
            preview = self.previews.get(token)
            if not preview or time.monotonic() - preview["created"] > 900:
                raise ValueError("恢复预览已失效，请重新预览")
            incoming, fingerprint = self.read(preview["path"])
            current, result, conflicts, missing, state = self.plan(connection, incoming, preview["mode"], preview["library_map"])
            if fingerprint != preview["fingerprint"] or state != preview["state"]:
                raise ValueError("备份或个人记录已变化，请重新预览")
            if missing:
                raise ValueError("仍有素材引用未匹配，不能恢复")
            recovery = self.publish(current, self.service.data_root / "backups", "before-restore")
            connection.execute("DELETE FROM playlist_items")
            for _ in range(32):
                connection.execute("DELETE FROM collections WHERE id NOT IN (SELECT parent_id FROM collections WHERE parent_id IS NOT NULL)")
            for table in PERSONAL:
                if table != "collections":
                    connection.execute(f"DELETE FROM {table}")
                fields = FIELDS[table].split()
                rows = collection_order(result[table]) if table == "collections" else result[table]
                connection.executemany(f"INSERT INTO {table}({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", ([row[field] for field in fields] for row in rows))
                if table == "effect_presets":
                    connection.executemany("UPDATE effect_presets SET revision=? WHERE name=?", ((str(uuid.uuid4()), row["name"]) for row in rows))
            response = {"token": token, "mode": preview["mode"], "recoveryPath": recovery["path"], "counts": {table: len(result[table]) for table in PERSONAL}, "alreadyApplied": False}
            connection.execute("INSERT INTO personal_restore_events VALUES(?,?,?)", (token, encoded(response).decode(), now()))
            return response

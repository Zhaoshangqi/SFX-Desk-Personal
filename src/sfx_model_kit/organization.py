from __future__ import annotations

import hashlib
import json
import math
import uuid

from .desktop_store import connect, now
from .external_reference import validate_external_reference
from .keyword_refinement import normalize_keyword_query
from .retrieval_policy import normalize_retrieval_policy


def text(value, name, limit, empty=False):
    if not isinstance(value, str) or len(value) > limit or "\0" in value or (not empty and not value.strip()):
        raise ValueError(f"{name} 无效（最多 {limit} 个字符）")
    return value.strip()


def validate_file_ids(values):
    if not isinstance(values, list) or len(values) > 500 or any(type(value) is not int or value <= 0 for value in values):
        raise ValueError("一次最多选择 500 个有效素材")
    return list(dict.fromkeys(values))


def validate_library_ids(values):
    if not isinstance(values, list) or len(values) > 500:
        raise ValueError("素材库范围必须是数组，最多 500 个 ID")
    for value in values:
        if text(value, "素材库 ID", 200) != value:
            raise ValueError("素材库 ID 不能包含首尾空白")
    return sorted(set(values))


def require_library_ids(connection, values):
    if connection.execute(
        "SELECT 1 FROM json_each(?) selected LEFT JOIN main.libraries library "
        "ON library.id=selected.value WHERE library.id IS NULL LIMIT 1",
        (json.dumps(values),),
    ).fetchone():
        raise ValueError("素材库不存在；未修改记录或扩大搜索范围")


def require_filter_libraries(connection, filters):
    selected = list(filters.get("libraryIds", []))
    if filters.get("libraryId"):
        selected.append(filters["libraryId"])
    if selected:
        require_library_ids(connection, selected)


def validate_filters(filters):
    if not isinstance(filters, dict):
        raise ValueError("筛选条件必须是对象")
    strings = {"libraryId", "ucs", "ucsCategory", "extension", "tag", "playlistId", "pathPrefix"}
    numbers = {"channels", "minDuration", "maxDuration"}
    if set(filters) - strings - numbers - {"favorite", "libraryIds"}:
        raise ValueError("包含不支持的筛选条件")
    filters = dict(filters)
    for key, value in filters.items():
        if key == "libraryIds":
            filters[key] = validate_library_ids(value)
        elif key == "pathPrefix":
            from .path_navigation import indexed_path
            indexed_path(value)
        elif key in strings:
            text(value, "筛选条件", 200, empty=True)
        elif key in numbers and value not in (None, ""):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("数值筛选条件无效")
            if key == "channels" and (value != int(value) or not 1 <= value <= 64):
                raise ValueError("声道筛选条件无效")
        elif key == "favorite" and type(value) is not bool:
            raise ValueError("收藏筛选条件无效")
    minimum, maximum = filters.get("minDuration"), filters.get("maxDuration")
    if minimum not in (None, "") and maximum not in (None, "") and minimum > maximum:
        raise ValueError("最短时长不能超过最长时长")
    return filters


SIMILARITY_SORTS = ("similarity-desc", "similarity-asc")


def search_options(options, *, keyword_refinement=False):
    if not isinstance(options, dict) or set(options) - {"query", "mode", "filters", "sort", "referenceId", "externalReference", "personalizationMode", "retrievalPolicy"}:
        raise ValueError("保存搜索的参数无效")
    query = options.get("query", "")
    output = {"query": normalize_keyword_query(query) if keyword_refinement else text(query, "查询", 1024, empty=True),
              "mode": options.get("mode", "hybrid"), "filters": validate_filters(options.get("filters", {})),
              "sort": options.get("sort", "relevance")}
    if output["mode"] not in ("hybrid", "keyword", "semantic", "audio") or output["sort"] not in ("relevance", "name", "duration", "random", *SIMILARITY_SORTS):
        raise ValueError("不支持的搜索模式或排序")
    if options.get("referenceId") is not None:
        output["referenceId"] = validate_file_ids([options["referenceId"]])[0]
    if "externalReference" in options:
        output["externalReference"] = validate_external_reference(options["externalReference"])
        if output["mode"] != "audio" or "referenceId" in output:
            raise ValueError("外部参考仅用于音频相似模式，不能与内部参考同时使用")
    if output["mode"] == "audio" and "referenceId" not in output and "externalReference" not in output:
        raise ValueError("相似搜索必须保存参考素材")
    if output["sort"] in SIMILARITY_SORTS:
        if output["mode"] != "audio" or "referenceId" not in output or output["query"] or not output["filters"].get("libraryId"):
            raise ValueError("库内相似排序需要参考素材及明确的素材库范围")
    personalization = options.get("personalizationMode", "neutral")
    if personalization not in ("neutral", "boost", "demote"):
        raise ValueError("个性化排序模式无效")
    if personalization != "neutral":
        output["personalizationMode"] = personalization
    retrieval = normalize_retrieval_policy(options.get("retrievalPolicy"))
    if retrieval is not None:
        output["retrievalPolicy"] = retrieval
    return output


class Organization:
    def __init__(self, service):
        self.service = service

    @staticmethod
    def require_files(connection, selected):
        if not selected:
            raise ValueError("请先选择素材")
        placeholders = ",".join("?" for _ in selected)
        found = {row[0] for row in connection.execute(f"SELECT id FROM audio_files WHERE id IN ({placeholders})", selected)}
        if found != set(selected):
            raise ValueError("选择中有不存在的素材，未修改任何记录")

    def batch_annotate(self, file_ids, add_tags=None, remove_tags=None, favorite=None, note=None):
        selected = validate_file_ids(file_ids)
        if favorite is not None and type(favorite) is not bool:
            raise ValueError("收藏状态无效")
        if note is not None:
            note = text(note, "收藏备注", 2000, empty=True)
        def tags(values):
            if not isinstance(values, list) or len(values) > 50:
                raise ValueError("一次最多编辑 50 个标签")
            return {text(value, "标签", 80) for value in values}
        additions, removals = tags([] if add_tags is None else add_tags), tags([] if remove_tags is None else remove_tags)
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.require_files(connection, selected)
            for file_id in selected:
                existing = {row[0] for row in connection.execute("SELECT tag FROM file_tags WHERE file_id=?", (file_id,))}
                updated = (existing - removals) | additions
                if len(updated) > 50:
                    raise ValueError("每个素材最多 50 个标签，未修改任何记录")
                connection.execute("DELETE FROM file_tags WHERE file_id=?", (file_id,))
                connection.executemany("INSERT INTO file_tags VALUES(?,?)", ((file_id, tag) for tag in sorted(updated)))
                if favorite is False:
                    connection.execute("DELETE FROM favorites WHERE file_id=?", (file_id,))
                elif favorite is True or note is not None:
                    connection.execute("INSERT OR IGNORE INTO favorites(file_id) VALUES(?)", (file_id,))
                    if note is not None:
                        connection.execute("UPDATE favorites SET note=? WHERE file_id=?", (note, file_id))
        return {"changed": len(selected)}

    @staticmethod
    def collection(connection, collection_id, expected_revision=None):
        row = connection.execute("SELECT * FROM collections WHERE id=?", (str(collection_id),)).fetchone()
        if row is None:
            raise ValueError("文件夹或播放列表不存在")
        if expected_revision is not None and (type(expected_revision) is not int or row["revision"] != expected_revision):
            raise ValueError("列表已被更新，请刷新后重试，未覆盖新内容")
        return row

    def save_collection(self, name, kind, parent_id=None, description="", collection_id=None, expected_revision=0):
        name, description = text(name, "名称", 120), text(description, "描述", 2000, empty=True)
        if kind not in ("folder", "playlist"):
            raise ValueError("集合类型无效")
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = self.collection(connection, collection_id, expected_revision) if collection_id else None
            if existing and existing["kind"] != kind:
                raise ValueError("不能转换文件夹和播放列表的类型")
            ancestor, depth = parent_id, 0
            while ancestor:
                if ancestor == collection_id:
                    raise ValueError("文件夹不能形成循环嵌套")
                parent = self.collection(connection, ancestor)
                if parent["kind"] != "folder":
                    raise ValueError("上级必须是文件夹")
                ancestor = parent["parent_id"]
                depth += 1
                if depth >= 32:
                    raise ValueError("文件夹嵌套最多 32 层")
            if existing and kind == "folder":
                height = connection.execute("""WITH RECURSIVE subtree(id,height) AS (
                    SELECT id,1 FROM collections WHERE id=?
                    UNION ALL SELECT child.id,subtree.height+1 FROM collections child
                    JOIN subtree ON child.parent_id=subtree.id WHERE subtree.height<=32
                ) SELECT max(height) FROM subtree""", (collection_id,)).fetchone()[0]
                if depth + height > 32:
                    raise ValueError("移动后子文件夹或列表会超过 32 层，未修改任何记录")
            duplicate = connection.execute("SELECT id FROM collections WHERE parent_id IS ? AND name=? COLLATE NOCASE AND id != ?", (parent_id, name, collection_id or "")).fetchone()
            if duplicate:
                raise ValueError("同一文件夹已有该名称，请使用其他名称")
            position = connection.execute("SELECT coalesce(max(position),-1)+1 FROM collections WHERE parent_id IS ?", (parent_id,)).fetchone()[0]
            if existing:
                connection.execute("UPDATE collections SET name=?,description=?,parent_id=?,position=?,revision=revision+1,updated_at=? WHERE id=?",
                    (name, description, parent_id, existing["position"] if existing["parent_id"] == parent_id else position, now(), collection_id))
            else:
                collection_id = str(uuid.uuid4())
                connection.execute("INSERT INTO collections VALUES(?,?,?,?,?,?,1,?)", (collection_id, parent_id, kind, name, description, position, now()))
            return dict(self.collection(connection, collection_id))

    def delete_collection(self, collection_id, expected_revision):
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self.collection(connection, collection_id, expected_revision)
            if connection.execute("SELECT 1 FROM collections WHERE parent_id=? LIMIT 1", (collection_id,)).fetchone():
                raise ValueError("不能删除非空文件夹，请先移动或删除其中的列表")
            connection.execute("DELETE FROM collections WHERE id=?", (collection_id,))
        return {"deleted": collection_id}

    def reorder_collections(self, parent_id, ordered_ids):
        if (not isinstance(ordered_ids, list) or any(not isinstance(value, str) or not value for value in ordered_ids)
                or len(ordered_ids) != len(set(ordered_ids))):
            raise ValueError("顺序必须包含每个同级项目且不能重复")
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = {row[0] for row in connection.execute("SELECT id FROM collections WHERE parent_id IS ?", (parent_id,))}
            if set(ordered_ids) != existing:
                raise ValueError("同级项目已变化，请刷新后重新排序")
            connection.executemany("UPDATE collections SET position=? WHERE id=?", enumerate(ordered_ids))
        return {"ordered": len(ordered_ids)}

    def edit_playlist(self, collection_id, expected_revision, add_ids=None, remove_ids=None, order=None, move_id=None, before_id=None):
        additions, removals = validate_file_ids([] if add_ids is None else add_ids), validate_file_ids([] if remove_ids is None else remove_ids)
        if order is not None and (not isinstance(order, list) or len(order) > 20000
                or any(type(value) is not int or value <= 0 for value in order)):
            raise ValueError("排序必须使用有效素材 ID，一次最多 20000 个")
        for value in (move_id, before_id):
            if value is not None:
                validate_file_ids([value])
        if before_id is not None and move_id is None:
            raise ValueError("请指定需要移动的素材")
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            playlist = self.collection(connection, collection_id, expected_revision)
            if playlist["kind"] != "playlist":
                raise ValueError("只能向播放列表添加素材")
            if additions:
                self.require_files(connection, additions)
            members = [row[0] for row in connection.execute("SELECT file_id FROM playlist_items WHERE collection_id=? ORDER BY position", (collection_id,))]
            members = list(dict.fromkeys([member for member in members if member not in removals] + additions))
            if len(members) > 20000:
                raise ValueError("每个播放列表最多 20000 个素材")
            if order is not None:
                if not isinstance(order, list) or len(order) != len(set(order)) or set(order) != set(members):
                    raise ValueError("排序必须包含列表中的全部素材且不能重复")
                members = order
            if move_id is not None:
                if move_id not in members or (before_id is not None and before_id not in members):
                    raise ValueError("移动的素材不在当前列表中")
                if move_id != before_id:
                    members.remove(move_id)
                    members.insert(members.index(before_id) if before_id is not None else len(members), move_id)
            connection.execute("DELETE FROM playlist_items WHERE collection_id=?", (collection_id,))
            connection.executemany("INSERT INTO playlist_items VALUES(?,?,?)", ((collection_id, file_id, position) for position, file_id in enumerate(members)))
            connection.execute("UPDATE collections SET revision=revision+1,updated_at=? WHERE id=?", (now(), collection_id))
            return dict(self.collection(connection, collection_id))

    def playlist_items(self, collection_id, offset=0, limit=200):
        offset, limit = max(0, int(offset)), max(1, min(500, int(limit)))
        with connect(self.service.database) as connection:
            connection.execute("BEGIN")
            playlist = self.collection(connection, collection_id)
            if playlist["kind"] != "playlist":
                raise ValueError("请选择播放列表")
            total = connection.execute("SELECT count(*) FROM playlist_items WHERE collection_id=?", (collection_id,)).fetchone()[0]
            selected = connection.execute("SELECT file_id FROM playlist_items WHERE collection_id=? ORDER BY position LIMIT ? OFFSET ?", (collection_id, limit, offset)).fetchall()
            items = [self.service._record(connection, row[0]) for row in selected]
        return {"collection": dict(playlist), "items": items, "total": total, "hasMore": offset + len(items) < total}

    def save_search(self, name, options, replace=False):
        name, options = text(name, "搜索名称", 120), search_options(options)
        with connect(self.service.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_filter_libraries(connection, options["filters"])
            if connection.execute("SELECT 1 FROM saved_searches WHERE name=?", (name,)).fetchone() and replace is not True:
                raise ValueError("该名称已存在，未覆盖已保存的搜索")
            connection.execute("INSERT OR REPLACE INTO saved_searches VALUES(?,?)", (name, json.dumps(options, ensure_ascii=False)))
        return {"name": name, "options": options}

    def delete_search(self, name):
        with connect(self.service.database) as connection:
            connection.execute("DELETE FROM saved_searches WHERE name=?", (text(name, "搜索名称", 120),))
        return {"deleted": name}

    def record_search(self, options, *, receipt_id=None):
        return self.service.history.enqueue(options, receipt_id=receipt_id)

    def search_history(self, committed):
        merged = {}
        pending = [{"options": entry["options"], "usedAt": entry["usedAt"],
                    "historyState": entry["state"], "receiptId": entry["receiptId"]}
                   for entry in self.service.history.recent(limit=30)]
        for entry in [{**entry, "historyState": "committed"} for entry in committed] + pending:
            signature = hashlib.sha256(json.dumps(entry["options"], sort_keys=True, ensure_ascii=False,
                                                  separators=(",", ":")).encode()).hexdigest()
            if signature not in merged or entry["usedAt"] >= merged[signature]["usedAt"]:
                merged[signature] = entry
        return [entry for signature, entry in sorted(merged.items(), key=lambda pair: (pair[1]["usedAt"], pair[0]), reverse=True)[:30]]

    def favorite_library(self, library_id, favorite):
        if type(favorite) is not bool:
            raise ValueError("收藏状态无效")
        with connect(self.service.database) as connection:
            if not connection.execute("SELECT 1 FROM libraries WHERE id=?", (library_id,)).fetchone():
                raise ValueError("素材库不存在")
            if favorite:
                connection.execute("INSERT OR IGNORE INTO library_favorites VALUES(?)", (library_id,))
            else:
                connection.execute("DELETE FROM library_favorites WHERE library_id=?", (library_id,))
        return {"libraryId": library_id, "favorite": favorite}

    def record_interaction(self, file_ids, action):
        selected = validate_file_ids(file_ids)
        if action not in ("play", "copy", "export", "drag"):
            raise ValueError("交互类型无效")
        with connect(self.service.database) as connection:
            self.require_files(connection, selected)
            connection.executemany("INSERT INTO interaction_history(file_id,action,used_at) VALUES(?,?,?)", ((file_id, action, now()) for file_id in selected))
            connection.execute("DELETE FROM interaction_history WHERE id NOT IN (SELECT id FROM interaction_history ORDER BY id DESC LIMIT 2000)")
        return {"recorded": len(selected)}

    def summary(self):
        with connect(self.service.database) as connection:
            connection.execute("BEGIN")
            collections = [dict(row) for row in connection.execute("SELECT c.*, (SELECT count(*) FROM playlist_items p WHERE p.collection_id=c.id) AS itemCount FROM collections c ORDER BY c.position,c.name")]
            tags = [dict(row) for row in connection.execute("SELECT tag,count(*) AS count FROM file_tags GROUP BY tag ORDER BY tag")]
            searches = [{"name": row[0], "options": json.loads(row[1])} for row in connection.execute("SELECT * FROM saved_searches ORDER BY name")]
            history = [{"options": json.loads(row[0]), "usedAt": row[1]} for row in connection.execute("SELECT options_json,used_at FROM user_search_history ORDER BY used_at DESC LIMIT 30")]
            recent = [dict(row) for row in connection.execute("SELECT h.file_id AS fileId,a.file_name AS fileName,h.action,h.used_at AS usedAt FROM interaction_history h JOIN audio_files a ON a.id=h.file_id ORDER BY h.id DESC LIMIT 50")]
            favorites = [row[0] for row in connection.execute("SELECT library_id FROM library_favorites ORDER BY library_id")]
        return {"collections": collections, "tags": tags, "savedSearches": searches, "searchHistory": self.search_history(history), "recent": recent, "favoriteLibraries": favorites}

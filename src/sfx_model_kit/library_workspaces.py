from __future__ import annotations

import json
import uuid

from .desktop_store import connect, now
from .organization import require_library_ids, text, validate_library_ids
from .request_context import checkpoint, commit_action
from .search_tree import catalog_read, decode, identifier


SETTINGS_KEY = "library_workspaces_v1"
MAX_WORKSPACES = 100
MAX_STATE_BYTES = 1_048_576


class LibraryWorkspaces:
    def __init__(self, database):
        self.database = database

    @staticmethod
    def _read(connection):
        row = connection.execute("SELECT value_json FROM main.app_settings WHERE key=?", (SETTINGS_KEY,)).fetchone()
        if row is None:
            return {"version": 1, "workspaces": [], "activeId": None}
        raw = row[0]
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_STATE_BYTES:
            raise ValueError("素材库工作区设置超过容量或已损坏；未扩大范围")
        state = decode(raw)
        if (not isinstance(state, dict) or set(state) != {"version", "workspaces", "activeId"}
                or type(state["version"]) is not int or state["version"] != 1
                or not isinstance(state["workspaces"], list) or len(state["workspaces"]) > MAX_WORKSPACES):
            raise ValueError("素材库工作区设置格式无效；未扩大范围")
        identifiers = set()
        for group in state["workspaces"]:
            if not isinstance(group, dict) or set(group) != {"id", "name", "libraryIds"}:
                raise ValueError("素材库工作区记录格式无效")
            group_id = identifier(group["id"])
            if (group_id in identifiers or text(group["name"], "工作区名称", 120) != group["name"]
                    or validate_library_ids(group["libraryIds"]) != group["libraryIds"]):
                raise ValueError("素材库工作区记录重复或未规范化")
            identifiers.add(group_id)
        if state["activeId"] is not None and identifier(state["activeId"]) not in identifiers:
            raise ValueError("活动素材库工作区不存在；未扩大范围")
        return state

    @staticmethod
    def _public(state):
        return {"workspaces": state["workspaces"], "activeId": state["activeId"]}

    @staticmethod
    def _find(state, workspace_id):
        identifier(workspace_id)
        for group in state["workspaces"]:
            if group["id"] == workspace_id:
                return group
        raise ValueError("素材库工作区不存在；未修改记录")

    @staticmethod
    def _write(connection, state):
        encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(encoded.encode("utf-8")) > MAX_STATE_BYTES:
            raise ValueError("素材库工作区设置超过容量；未修改记录")
        checkpoint()
        connection.execute(
            "INSERT INTO main.app_settings(key,value_json,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
            (SETTINGS_KEY, encoded, now()),
        )
        commit_action(connection.commit)

    def list(self):
        with catalog_read(self.database) as connection:
            state = self._read(connection)
            return self._public(state)

    def save(self, name, library_ids, id=None):
        name = text(name, "工作区名称", 120)
        selected = validate_library_ids(library_ids)
        with connect(self.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            state = self._read(connection)
            if id is None:
                if len(state["workspaces"]) >= MAX_WORKSPACES:
                    raise ValueError("最多保存 100 个素材库工作区")
                group = {"id": str(uuid.uuid4()), "name": name, "libraryIds": selected}
                state["workspaces"].append(group)
            else:
                group = self._find(state, id)
                group.update(name=name, libraryIds=selected)
            require_library_ids(connection, selected)
            self._write(connection, state)
            return self._public(state)

    def delete(self, workspace_id):
        with connect(self.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            state = self._read(connection)
            group = self._find(state, workspace_id)
            state["workspaces"].remove(group)
            if state["activeId"] == workspace_id:
                state["activeId"] = None
            self._write(connection, state)
            return self._public(state)

    def select(self, workspace_id):
        with connect(self.database) as connection:
            connection.execute("BEGIN IMMEDIATE")
            state = self._read(connection)
            if workspace_id is not None:
                group = self._find(state, workspace_id)
                require_library_ids(connection, group["libraryIds"])
            state["activeId"] = workspace_id
            self._write(connection, state)
            return self._public(state)

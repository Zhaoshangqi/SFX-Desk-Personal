from __future__ import annotations

import json
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

from .desktop_store import connect
from .audio_discovery import VISIBLE_INDEXED_AUDIO


def indexed_path(value: str) -> PurePath:
    if not isinstance(value, str) or not value or len(value) > 32760:
        raise ValueError("Indexed path must be nonempty text of at most 32760 characters")
    if any(ord(character) < 32 or 0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise ValueError("Indexed path contains invalid characters")
    normalized = value.replace("/", "\\")
    if normalized[:8].lower() == "\\\\?\\unc\\":
        normalized = "\\\\?\\UNC\\" + normalized[8:]
    windows = PureWindowsPath(normalized)
    path = windows if windows.drive or value.startswith("\\") else PurePosixPath(value)
    segments = value.replace("\\", "/").split("/") if isinstance(path, PureWindowsPath) else value.split("/")
    if not path.is_absolute() or any(segment in (".", "..") for segment in segments) or value.startswith("\\\\.\\"):
        raise ValueError("Indexed path must be absolute without traversal components")
    return path


def browse_paths(database: Path, library_id: str, parent_path: str | None = None) -> dict:
    if not isinstance(library_id, str) or not library_id.strip() or len(library_id) > 200 or "\0" in library_id:
        raise ValueError("Library ID is invalid")
    with connect(database) as connection:
        connection.execute("BEGIN")
        library = connection.execute("SELECT root_path FROM libraries WHERE id=?", (library_id,)).fetchone()
        if library is None:
            raise ValueError("Library does not exist")
        root_text = library["root_path"]
        root = indexed_path(root_text)
        parent = root if parent_path is None else indexed_path(parent_path)
        if not parent.is_relative_to(root):
            raise ValueError("Parent path is outside the library")
        depth = len(parent.relative_to(root).parts)
        canonical_parent = root_text if not depth else None
        nodes = {}
        count = 0
        has_children = False
        for row in connection.execute(
            "SELECT parent_path,count(*) AS count FROM audio_files a WHERE library_id=? AND " + VISIBLE_INDEXED_AUDIO + " "
            "GROUP BY parent_path ORDER BY parent_path COLLATE NOCASE,parent_path", (library_id,),
        ):
            try:
                folder = indexed_path(row["parent_path"])
            except ValueError:
                continue
            if not folder.is_relative_to(parent):
                continue
            relative = folder.relative_to(root).parts
            if canonical_parent is None:
                canonical_parent = str(root.joinpath(*relative[:depth]))
            count += row["count"]
            if len(relative) <= depth:
                continue
            has_children = True
            if parent_path is None:
                continue
            child = root.joinpath(*relative[:depth + 1])
            node = nodes.setdefault(child, {"path": str(child), "name": child.name, "count": 0, "hasChildren": False})
            node["count"] += row["count"]
            node["hasChildren"] |= len(relative) > depth + 1
        if parent_path is None:
            name = root.name or (root.drive.rsplit("\\", 1)[-1] if root.drive.startswith("\\\\") else root_text)
            return {"nodes": [{"path": root_text, "name": name or root_text, "count": count, "hasChildren": has_children}], "parentPath": None}
        if canonical_parent is None:
            raise ValueError("Parent path does not exist in the library index")
        return {"nodes": sorted(nodes.values(), key=lambda node: (node["name"].casefold(), node["path"])), "parentPath": canonical_parent}


def path_prefix_filter(database: Path, prefix: str, library_id: str | None = None) -> tuple[str, list]:
    parent = indexed_path(prefix)
    with connect(database) as connection:
        connection.execute("BEGIN")
        statement = "SELECT id,root_path FROM libraries"
        parameters = []
        if library_id not in (None, ""):
            statement += " WHERE id=?"
            parameters.append(library_id)
        libraries = []
        for row in connection.execute(statement, parameters):
            try:
                root = indexed_path(row["root_path"])
            except ValueError:
                continue
            if parent.is_relative_to(root):
                libraries.append(row["id"])
        if not libraries:
            return "0", []
        folders = []
        for row in connection.execute(
            "SELECT library_id,parent_path FROM audio_files "
            "WHERE library_id IN (SELECT value FROM json_each(?)) GROUP BY library_id,parent_path",
            (json.dumps(libraries, ensure_ascii=False),),
        ):
            try:
                folder = indexed_path(row["parent_path"])
            except ValueError:
                continue
            if folder.is_relative_to(parent):
                folders.append((row["library_id"], row["parent_path"]))
        return (
            "(a.library_id,a.parent_path) IN "
            "(SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?))",
            [json.dumps(folders, ensure_ascii=False)],
        )

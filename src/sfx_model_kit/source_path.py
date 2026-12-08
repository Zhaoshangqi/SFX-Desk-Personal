import os
from pathlib import Path

from .audio_discovery import is_reserved_indexed_audio

_ROUTES = Path(__file__).with_name("source_path_routes.sql").read_text(encoding="utf-8")


def _safe_absolute(path: Path) -> bool:
    return (
        path.is_absolute()
        and ".." not in path.parts
        and (os.name != "nt" or all(":" not in part for part in path.parts[1:]))
    )


def _components(path: Path) -> tuple[str, ...]:
    return tuple(part.lower() for part in path.parts) if os.name == "nt" else path.parts


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def resolve_source(rows) -> Path:
    if not rows:
        raise ValueError("Audio file no longer exists in the index")
    indexed = rows[0][0]
    if is_reserved_indexed_audio(indexed):
        raise ValueError("这是 macOS 附属文件，不是音频。请选择不在 __MACOSX 文件夹中的原音效。")
    source = Path(indexed)
    candidates = []
    if _safe_absolute(source):
        if _is_file(source):
            return source
        parts = _components(source)
        for _, original, replacement in rows:
            if original is None or replacement is None:
                continue
            root, target = Path(original), Path(replacement)
            length = len(root.parts)
            if (
                _safe_absolute(root)
                and _safe_absolute(target)
                and length < len(parts)
                and parts[:length] == _components(root)
            ):
                candidates.append((length, target.joinpath(*source.parts[length:])))
    attempted = []
    for _, candidate in sorted(candidates, key=lambda route: -route[0]):
        if _is_file(candidate):
            return candidate
        attempted.append(str(candidate))
    mappings = '；已检查替代路径: ' + '；'.join(attempted[:3]) if attempted else '；尚无匹配的替代路径映射'
    raise FileNotFoundError('素材路径不可用，请检查映射盘或网络连接: ' + indexed + mappings
                            + '。索引已保留；仅共享盘暂时离线时，恢复连接即可，无需重新扫描。')


def read_routes(connection, file_id):
    return connection.execute(_ROUTES, (int(file_id),)).fetchall()

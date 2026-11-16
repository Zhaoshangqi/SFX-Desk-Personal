import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=4)
def _labels(path, modified_ns, size):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = payload.get("entries", [])
    return {entry["catid"].casefold(): (entry.get("cat_zh", ""), entry.get("sub_zh", ""))
            for entry in entries if isinstance(entry, dict) and isinstance(entry.get("catid"), str)
            and isinstance(entry.get("cat_zh", ""), str) and isinstance(entry.get("sub_zh", ""), str)}


def translated_categories(categories, model_root):
    path = Path(model_root) / "listening_mirror" / "ucs_dictionary.json"
    try:
        stat = path.stat()
        labels = _labels(str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, TypeError, AttributeError):
        labels = {}
    return [{**category, "categoryZh": labels.get(category["catid"].casefold(), ("", ""))[0],
             "subcategoryZh": labels.get(category["catid"].casefold(), ("", ""))[1]} for category in categories]

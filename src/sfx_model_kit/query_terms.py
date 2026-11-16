import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def sound_query_terms():
    payload = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf8"))
    terms = payload["terms"]
    if payload["version"] != 1 or len(terms) != payload["entryCount"]:
        raise ValueError("Invalid sound query terms table")
    if any(not isinstance(pair, list) or len(pair) != 2
           or any(not isinstance(value, str) or not value for value in pair) for pair in terms):
        raise ValueError("Invalid sound query term")
    return tuple(tuple(pair) for pair in terms)


def prepare_query_terms(text):
    if len(text) > 2048:
        raise ValueError("中文描述过长，请缩短后重试")
    for source, target in sound_query_terms():
        text = text.replace(source, target)
    return text

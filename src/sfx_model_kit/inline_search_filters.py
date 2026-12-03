"""Parse global duration and format clauses without changing the text query language."""

import re
from typing import NamedTuple


_TOKEN = re.compile(r'(?:[^\s"\u201c]|"[^"]*(?:"|$)|\u201c[^\u201d]*(?:\u201d|$))+')
_DURATION = re.compile(r"(<=|>=|<|>|=)?([0-9]{1,9})(?:\.([0-9]{1,3}))?(ms|s)?", re.IGNORECASE)
_EXTENSION = re.compile(r"\.?([a-z0-9]{1,16})", re.ASCII | re.IGNORECASE)


class InlineCondition(NamedTuple):
    field: str
    comparison: str
    value: int | str


def split_inline_filters(query: str) -> tuple[str, tuple[InlineCondition, ...]]:
    pieces = []
    conditions = []
    start = 0
    for token in _TOKEN.finditer(query):
        field, separator, value = token.group().partition(":")
        field = field.lower()
        if field == "dur" and separator:
            match = _DURATION.fullmatch(value)
            if match is None or (match[4] and match[4].lower() == "ms" and match[3]):
                raise ValueError("时长条件无效。示例：dur:<2s、dur:>=250ms")
            whole = int(match[2])
            duration_ms = (whole if (match[4] or "").lower() == "ms"
                           else whole * 1000 + int((match[3] or "").ljust(3, "0")))
            condition = InlineCondition("duration", match[1] or "=", duration_ms)
        elif field == "type" and separator:
            match = _EXTENSION.fullmatch(value)
            if match is None:
                raise ValueError("格式条件无效。示例：type:wav")
            condition = InlineCondition("extension", "=", match[1].lower())
        else:
            continue
        pieces.append(query[start:token.start()])
        start = token.end()
        conditions.append(condition)
    if not conditions:
        return query, ()
    pieces.append(query[start:])
    return "".join(pieces).strip(), tuple(conditions)

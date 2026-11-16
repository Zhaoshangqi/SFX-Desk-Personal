"""Pure compiled-default native lexical/fusion policy, not query translation.

Evidence: 0x1435C1770, 0x142F5B620, 0x142FB2840, 0x142F93800,
0x142F86280 and schema-weight constructor 0x142F8D2A0. Unicode case and
alphanumeric properties use Python's tables; their version parity with the
native runtime is unverified. Exact native tie order is also unverified.
"""

from __future__ import annotations

import math
import re
from collections.abc import Hashable, Iterable, Mapping


VERSION = "soundseeker-native-score-v1"
BM25_WEIGHTS = (5, 3, 2.5, 2.5, 2.5, 2, 0, 0, 2, 1, 1, 1)
LEXICAL_LIMIT = 2000
TEXT_ONLY_LIMIT = 100

_WHITESPACE = (
    "\t\n\v\f\r \u0085\u00a0\u1680\u2028\u2029\u202f\u205f\u3000"
    + "".join(chr(codepoint) for codepoint in range(0x2000, 0x200B))
)
_PUNCTUATION = "!,./:;?|~\u00b7\u3001\u3002\uff01\uff0c\uff0e\uff0f\uff1a\uff1b\uff1f\uff5c\uff5e"
_TOKEN_SPLIT = re.compile("[" + re.escape(_WHITESPACE + _PUNCTUATION) + "]+")
_STOPWORDS = frozenset("a an the and or of in on at to for with by from is it as be are was were this that its".split())
_AUDIO_EXTENSIONS = frozenset("wav aiff aif flac mp3 ogg m4a wma".split())
_SYNONYMS = {
    "whoosh": ("swoosh", "swish", "pass by", "fly by", "air"),
    "impact": ("hit", "punch", "slam", "thud", "bang", "crash"),
    "shimmer": ("sparkle", "glitter", "twinkle", "glint", "shine"),
    "bling": ("sparkle", "chime", "bell", "bright", "ping"),
    "stinger": ("accent", "riser", "hit", "sting"),
    "tonal": ("pitch", "tone", "note", "harmonic", "drone"),
    "explosion": ("boom", "blast", "detonate", "burst", "bang"),
    "wobble": ("vibrato", "oscillate", "modulate", "warble", "flutter"),
    "movement": ("motion", "travel", "pass", "swoosh"),
    "zap": ("electric", "spark", "shock", "discharge"),
    "noise": ("static", "hiss", "grain", "texture"),
    "filter": ("sweep", "cutoff", "resonance", "eq"),
    "ascending": ("rising", "up", "riser", "climb"),
    "descending": ("falling", "down", "downer", "drop"),
    "delay": ("echo", "repeat", "reverb", "tail"),
    "sword": ("blade", "slash", "swipe", "cut", "katana"),
    "bell": ("chime", "ring", "ding", "gong"),
}


def compile_semantic_terms(query: str) -> str:
    """Return the default OR MATCH parameter, or an empty string for no terms.

    ASCII quotes are removed before quote-wrapping; they are not escaped.
    Only U+4E00..U+9FFF characters contribute additional overlapping pairs.
    AND-first is compiled-disabled and is not enabled by this pure function.
    """
    if not isinstance(query, str):
        raise TypeError("Semantic query must be a string")
    try:
        query.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("Semantic query must be valid UTF-8") from error
    tokens = [
        token for token in _TOKEN_SPLIT.split(query.lower())
        if (len(token) > 1 or (len(token) == 1 and "\u4e00" <= token < "\ua000"))
        and token not in _STOPWORDS and token not in _AUDIO_EXTENSIONS
    ]
    terms = dict.fromkeys(tokens)
    for token in tokens:
        for synonym in _SYNONYMS.get(token, ()):
            terms.setdefault(synonym, None)
        characters = "".join(character for character in token if "\u4e00" <= character < "\ua000")
        if len(characters) == 1:
            terms.setdefault(characters, None)
        else:
            for offset in range(len(characters) - 1):
                terms.setdefault(characters[offset:offset + 2], None)
    quoted = []
    for term in terms:
        sanitized = term.replace('"', "")
        if any(character.isalnum() for character in sanitized):
            quoted.append('"' + sanitized + '"')
    return " OR ".join(quoted)


def _finite_score(score: float) -> float:
    value = float(score)
    if not math.isfinite(value):
        raise ValueError("Ranking scores must be finite")
    return value


def normalize_bm25(raw_scores: Iterable[tuple[Hashable, float]]) -> dict[Hashable, float]:
    """Invert raw BM25 extrema before last-record-wins key deduplication.

    The caller must apply SQL ORDER BY score LIMIT LEXICAL_LIMIT first.
    A finite range <=1e-9 gives every returned record a normalized score of 1.
    """
    rows = [(file_id, _finite_score(score)) for file_id, score in raw_scores]
    if not rows:
        return {}
    minimum = min(score for _, score in rows)
    maximum = max(score for _, score in rows)
    span = _finite_score(maximum - minimum)
    return {
        file_id: (maximum - score) / span if span > 1e-9 else 1.0
        for file_id, score in rows
    }


def fuse_rankings(
    semantic_scores: Iterable[tuple[Hashable, float]],
    text_scores: Mapping[Hashable, float],
) -> list[tuple[Hashable, float]]:
    """Rank (ID, score) pairs using native V2 defaults without output filtering.

    M includes every supplied semantic candidate, even duplicate IDs; the first
    semantic record for each ID wins. Text scores must already be normalized.
    Only absent-semantic additions are capped to 100. Ties preserve input order,
    rather than claiming the native hash/sort implementation's exact tie order.
    """
    semantic_rows = [(file_id, _finite_score(score)) for file_id, score in semantic_scores]
    normalized_text = {file_id: _finite_score(score) for file_id, score in text_scores.items()}
    maximum = max(0.0, max((score for _, score in semantic_rows), default=0.0))
    alpha = 0.7 if maximum >= 0.7 else 0.5
    relative_threshold = 0.55 * maximum
    combined = {}
    for file_id, semantic in semantic_rows:
        if file_id in combined:
            continue
        lexical = normalized_text.get(file_id, 0.0)
        gate = 1.0
        if relative_threshold > 0 and semantic < relative_threshold:
            ratio = semantic / relative_threshold
            gate = ratio * ratio
        effective_text = 0.3 * lexical if lexical >= 0.85 and semantic < 0.65 else lexical
        score = alpha * semantic + (1.0 - alpha) * effective_text * gate
        if semantic >= 0.7:
            score = max(score, alpha * semantic + 0.05)
        combined[file_id] = _finite_score(score)
    text_only = [
        (file_id, _finite_score(0.25 * score))
        for file_id, score in normalized_text.items() if file_id not in combined
    ]
    text_only.sort(key=lambda row: row[1], reverse=True)
    combined.update(text_only[:TEXT_ONLY_LIMIT])
    return sorted(combined.items(), key=lambda row: row[1], reverse=True)

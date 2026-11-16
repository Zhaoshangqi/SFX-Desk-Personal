"""Independent, pure client-refinement semantics, not a root FTS query language."""

from dataclasses import dataclass
import re
from typing import Iterator


REFINEMENT_POLICY = "keyword-refinement-v1"
PROJECTION_POLICY = "soundseeker-fields-native-fallback-v1"

_IMPORTED_FIELDS = (
    "sm_description", "sm_keywords", "sm_category", "sm_subcategory",
    "sm_designer", "sm_recordist", "ucs_category", "ucs_subcategory",
    "ucs_description", "derived_ucs_category", "derived_ucs_subcategory",
    "cls_ucs_category", "cls_ucs_catshort",
)
_NATIVE_FIELDS = ("description", "keywords", "ucs_category", "ucs_subcategory")
_IGNORED_EXTENSIONS = frozenset({"wav", "aif", "aiff", "flac", "mp3", "ogg", "m4a", "wma"})
_CLIENT_WHITESPACE = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_SPACE_CLASS = re.escape(_CLIENT_WHITESPACE)
_LEXEMES = re.compile(
    r"(?P<alternative>[,，])|(?P<open>\()|(?P<close>\))|"
    rf"(?P<exclude>(?<![^{_SPACE_CLASS},，(])-)|"
    r'(?P<phrase>"[^"]*"?)|'
    rf'(?P<term>[^{_SPACE_CLASS},，()"]+)'
)
_CURLY_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_ASCII_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")
_ASCII_ACRONYM_BOUNDARY = re.compile(r"([A-Z])([A-Z][a-z])")
_WORDS = re.compile(r"[^\W_]+")
_ASCII_TERM = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True, slots=True)
class _Atom:
    value: str
    prefix: bool
    substring: bool

    def matches(self, lower_text: str, words: frozenset[str]) -> bool:
        if self.value not in lower_text:
            return False
        if self.substring:
            return True
        if self.prefix:
            return any(word.startswith(self.value) for word in words)
        return self.value in words


@dataclass(frozen=True, slots=True)
class KeywordQuery:
    """Immutable predicate compiled by :func:`compile_keyword_query`."""

    required: tuple[tuple[_Atom, ...], ...]
    excluded: tuple[tuple[_Atom, ...], ...]
    blank: bool = False

    def matches(self, text: str) -> bool:
        _require_string(text, "text")
        if self.blank:
            return True
        if not self.required:
            return False
        lower_text = text.lower()
        if not all(any(atom.value in lower_text for atom in group) for group in self.required):
            return False
        separated = _ASCII_CAMEL_BOUNDARY.sub(r"\1 \2", text)
        separated = _ASCII_ACRONYM_BOUNDARY.sub(r"\1 \2", separated)
        words = frozenset(_WORDS.findall(separated.lower()))
        return all(
            any(atom.matches(lower_text, words) for atom in group)
            for group in self.required
        ) and not any(
            atom.matches(lower_text, words)
            for group in self.excluded
            for atom in group
        )


def _require_string(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")


def _lex(query: str) -> Iterator[tuple[str, str]]:
    for match in _LEXEMES.finditer(query.translate(_CURLY_QUOTES)):
        kind = match.lastgroup
        value = match.group()
        if kind == "phrase":
            value = value[1:]
            if value.endswith('"'):
                value = value[:-1]
            value = value.strip(_CLIENT_WHITESPACE)
            if not value:
                continue
        elif kind == "term" and value.upper() == "OR":
            kind = "alternative"
        yield kind, value


def _make_atom(token: tuple[str, str]) -> _Atom | None:
    kind, value = token
    if kind not in ("term", "phrase") or not any(character.isalnum() for character in value):
        return None
    lowered = value.lower()
    if lowered in _IGNORED_EXTENSIONS:
        return None
    if kind == "phrase":
        return _Atom(lowered, prefix=False, substring=True)
    prefix = "*" in value
    if prefix:
        if value.count("*") != 1 or not value.endswith("*"):
            return None
        lowered = value[:-1].lower()
    return _Atom(lowered, prefix=prefix, substring=_ASCII_TERM.fullmatch(lowered) is None)


def _read_part(first: tuple[str, str], remaining: Iterator[tuple[str, str]]) -> list[_Atom]:
    if first[0] != "open":
        atom = _make_atom(first)
        return [] if atom is None else [atom]
    atoms = []
    for token in remaining:
        if token[0] == "close":
            break
        atom = _make_atom(token)
        if atom is not None:
            atoms.append(atom)
    return atoms


def normalize_keyword_query(query: str) -> str:
    _require_string(query, "query")
    if len(query) > 1024 or "\0" in query:
        raise ValueError("keyword query must not exceed 1024 characters")
    return query.strip(_CLIENT_WHITESPACE)


def compile_keyword_query(query: str) -> KeywordQuery:
    """Compile shallow alternatives/exclusions; reject invalid input and length >1024."""
    query = normalize_keyword_query(query)
    if not query:
        return KeywordQuery((), (), blank=True)
    required = []
    excluded = []
    remaining = iter(_lex(query))
    current = next(remaining, None)
    while current is not None:
        if current[0] in ("alternative", "close"):
            current = next(remaining, None)
            continue
        exclusion = current[0] == "exclude"
        if exclusion:
            current = next(remaining, None)
            if current is None:
                break
        atoms = _read_part(current, remaining)
        current = next(remaining, None)
        if not atoms:
            continue
        while current is not None and current[0] == "alternative":
            continuation = next(remaining, None)
            if continuation is None:
                current = None
                break
            atoms.extend(_read_part(continuation, remaining))
            current = next(remaining, None)
        destination = excluded if exclusion else required
        destination.append(tuple(atoms))
    return KeywordQuery(tuple(required), tuple(excluded))


def keyword_text(file_name: str, metadata: dict, fallback: dict | None = None) -> str:
    """Project live filename and raw imported fields, or named native text only.

    Any listed imported key selects the imported branch, even when null/empty.
    Otherwise supplied current fallback keys override native metadata keys;
    missing fallback keys use metadata, without reviving explicit null/empty.
    Only consumed fields are validated; unrelated metadata is never coerced.
    """
    _require_string(file_name, "file_name")
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    if fallback is not None and not isinstance(fallback, dict):
        raise ValueError("fallback must be an object or None")
    imported = any(field in metadata for field in _IMPORTED_FIELDS)
    fields = _IMPORTED_FIELDS if imported else _NATIVE_FIELDS
    parts = [file_name] if file_name else []
    for field in fields:
        source = metadata
        if not imported and fallback is not None and field in fallback:
            source = fallback
        value = source.get(field)
        if value is None:
            continue
        _require_string(value, field)
        if value:
            parts.append(value)
    return " ".join(parts)

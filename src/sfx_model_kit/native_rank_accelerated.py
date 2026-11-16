"""Full-result float64 fusion; the pure implementation remains the fallback oracle."""

import numpy as np

from . import native_rank
from .request_context import checkpoint


MIN_FAST_ROWS = 8192


class NumericRankings:
    def __init__(self, identifiers, scores):
        identifiers.flags.writeable = False
        scores.flags.writeable = False
        self.identifiers = identifiers
        self.scores = scores

    def __len__(self):
        return len(self.identifiers)

    def to_rows(self):
        checkpoint()
        return list(zip(self.identifiers.tolist(), self.scores.tolist()))

    def retain(self, accepted_ids):
        checkpoint()
        accepted = np.fromiter(accepted_ids, dtype=np.int64, count=len(accepted_ids))
        mask = np.isin(self.identifiers, accepted)
        checkpoint()
        return NumericRankings(self.identifiers[mask], self.scores[mask]).to_rows()


def fuse_rankings(semantic_scores, text_scores, *, sort_results=True):
    """Preserve oracle score bits, first semantic occurrence, and stable tie order.

    Only large tuple-pair inputs with plain signed-int64 IDs, float/int scores,
    and a plain text dict use NumPy. Other inputs retain oracle behavior.
    This never caps semantic results or changes the lexical-only limit.
    """
    checkpoint()
    rows = list(semantic_scores)
    if len(rows) < MIN_FAST_ROWS or type(text_scores) is not dict:
        return native_rank.fuse_rankings(rows, text_scores)
    if any(type(row) is not tuple for row in rows):
        return native_rank.fuse_rankings(rows, text_scores)
    if any(type(identifier) is not int or not -(2**63) <= identifier < 2**63
           or type(score) not in (float, int) for identifier, score in rows):
        return native_rank.fuse_rankings(rows, text_scores)
    if any(type(identifier) is not int or not -(2**63) <= identifier < 2**63
           or type(score) not in (float, int) for identifier, score in text_scores.items()):
        return native_rank.fuse_rankings(rows, text_scores)

    return _fuse_numeric(rows, text_scores, sort_results)


def fuse_catalog_rankings(semantic_scores, text_scores, *, sort_results=True, columnar=False):
    """Internal catalog path: SQLite int64 IDs and vector-search numeric scores.

    The catalog/vector boundary establishes scalar types; finite-score checks
    and duplicate/tie semantics remain in the shared numeric implementation.
    Arbitrary caller inputs must use fuse_rankings instead.
    """
    checkpoint()
    if len(semantic_scores) < MIN_FAST_ROWS:
        return native_rank.fuse_rankings(semantic_scores, text_scores)
    return _fuse_numeric(semantic_scores, text_scores, sort_results, columnar=columnar)


def _fuse_numeric(rows, text_scores, sort_results, *, columnar=False):

    checkpoint()
    values = np.fromiter(rows, dtype=np.dtype([("id", "<i8"), ("score", "<f8")]), count=len(rows))
    identifiers = values["id"]
    semantic = values["score"]
    lexical = {identifier: float(score) for identifier, score in text_scores.items()}
    if not np.isfinite(semantic).all() or not np.isfinite(list(lexical.values())).all():
        raise ValueError("Ranking scores must be finite")
    maximum = max(0.0, float(semantic.max()))
    alpha = 0.7 if maximum >= 0.7 else 0.5
    relative_threshold = 0.55 * maximum
    id_list = identifiers.tolist()
    members = set(id_list)
    if len(members) != len(identifiers):
        _, first = np.unique(identifiers, return_index=True)
        first.sort()
        identifiers = identifiers[first]
        semantic = semantic[first]
        id_list = identifiers.tolist()
    checkpoint()
    text = np.asarray([lexical.get(identifier, 0.0) for identifier in id_list], dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore", under="ignore"):
        gate = np.ones(len(semantic), dtype=np.float64)
        if relative_threshold > 0:
            below = semantic < relative_threshold
            ratio = semantic[below] / relative_threshold
            gate[below] = ratio * ratio
        effective = text.copy()
        damped = (text >= 0.85) & (semantic < 0.65)
        effective[damped] = 0.3 * text[damped]
        scores = alpha * semantic + ((1.0 - alpha) * effective) * gate
        strong = semantic >= 0.7
        scores[strong] = np.maximum(scores[strong], alpha * semantic[strong] + 0.05)
    if not np.isfinite(scores).all():
        raise ValueError("Ranking scores must be finite")
    checkpoint()
    text_only = [(identifier, 0.25 * score) for identifier, score in lexical.items() if identifier not in members]
    text_only.sort(key=lambda pair: pair[1], reverse=True)
    text_only = text_only[:native_rank.TEXT_ONLY_LIMIT]
    if text_only:
        identifiers = np.concatenate((identifiers, np.asarray([identifier for identifier, score in text_only], dtype=np.int64)))
        scores = np.concatenate((scores, np.asarray([score for identifier, score in text_only], dtype=np.float64)))
    order = np.argsort(-scores, kind="stable") if sort_results else slice(None)
    checkpoint()
    result = NumericRankings(identifiers[order], scores[order])
    return result if columnar else result.to_rows()

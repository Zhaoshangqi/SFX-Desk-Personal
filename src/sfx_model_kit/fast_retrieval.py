import math

import numpy as np

from .request_context import RequestCancelled, checkpoint


ANN_LIMIT = 4096
KEYWORD_LIMIT = 2000


def candidates(service, connection, embedding, allowed, keyword):
    diagnostic = dict(backend='complete', scopeCount=len(allowed), candidateLimit=ANN_LIMIT + KEYWORD_LIMIT,
                      qualityCertified=False, fallbackReason=None)

    def fallback(reason):
        diagnostic['fallbackReason'] = reason
        return None, diagnostic

    checkpoint()
    if len(allowed) <= ANN_LIMIT:
        return fallback('small_scope')
    manager = service.ann_preview
    if manager is None:
        return fallback('index_unavailable')
    try:
        manager.refresh()
        rows = manager.search(connection, np.asarray(embedding, dtype=np.float32).reshape(-1), allowed, limit=ANN_LIMIT)
        if rows is None:
            return fallback('index_unavailable')
        scores = {}
        for identifier, score in rows[:ANN_LIMIT]:
            checkpoint()
            if not math.isfinite(score) or not -1 - 1e-5 <= score <= 1 + 1e-5:
                return fallback('invalid_candidates')
            if identifier in allowed:
                scores[identifier] = max(scores.get(identifier, -math.inf), score)
        if not scores:
            return fallback('empty_scope_candidates')
        keyword_ids = {identifier for identifier, _ in keyword[:KEYWORD_LIMIT] if identifier in allowed}
        missing = keyword_ids - scores.keys()
        if missing:
            for identifier, score in service._semantic(connection, embedding, missing, len(missing), strict_scores=True):
                checkpoint()
                if not math.isfinite(score) or not -1 - 1e-5 <= score <= 1 + 1e-5:
                    return fallback('invalid_candidates')
                if identifier in missing:
                    scores[identifier] = score
        diagnostic['backend'] = 'approximate'
        diagnostic['semanticCandidates'] = len(scores)
        return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0])), diagnostic
    except RequestCancelled:
        raise
    except Exception:
        return fallback('index_error')

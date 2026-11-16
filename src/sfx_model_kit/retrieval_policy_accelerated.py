import numpy as np

from . import retrieval_policy
from .native_rank_accelerated import NumericRankings
from .request_context import checkpoint


def summarize_scores(semantic, automatic):
    checkpoint()
    if len(semantic) < 8192 or any(type(score) not in (int, float) for _, score in semantic):
        return retrieval_policy.summarize_scores(semantic, automatic)
    return summarize_catalog_scores(semantic, automatic)


def summarize_catalog_scores(semantic, automatic):
    """Internal vector-search numeric pairs; retain finite/range checks."""
    checkpoint()
    if len(semantic) < 8192:
        return retrieval_policy.summarize_scores(semantic, automatic)
    try:
        scores = np.fromiter((score for _, score in semantic), dtype=np.float64, count=len(semantic))
    except (OverflowError, TypeError, ValueError):
        return retrieval_policy.summarize_scores(semantic, automatic)
    if not np.isfinite(scores).all() or np.any(scores < -1 - 1e-5) or np.any(scores > 1 + 1e-5):
        return retrieval_policy.summarize_scores(semantic, automatic)
    np.clip(scores, -1., 1., out=scores)
    center = float(np.median(scores)) if automatic else None
    deviation = float(np.median(np.abs(scores - center))) if automatic else None
    checkpoint()
    return scores.tolist(), center, deviation


def apply_retrieval_policy(ranked, keyword, semantic, policy, **options):
    return retrieval_policy.apply_retrieval_policy(ranked, keyword, semantic, policy,
                                                   _summarize=summarize_scores, **options)


def apply_catalog_retrieval_policy(ranked, keyword, semantic, policy, **options):
    result, diagnostics = retrieval_policy.apply_retrieval_policy(ranked, keyword, semantic, policy,
        _summarize=summarize_catalog_scores,
        _filter=(lambda rows, accepted: rows.retain(accepted)) if isinstance(ranked, NumericRankings) else None,
        **options)
    return (result.to_rows() if isinstance(result, NumericRankings) else result), diagnostics

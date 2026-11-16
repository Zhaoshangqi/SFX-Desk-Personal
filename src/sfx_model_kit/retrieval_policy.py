from __future__ import annotations

import math
from statistics import median


def normalize_retrieval_policy(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Retrieval policy must be an object")
    mode = value.get("mode")
    if type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError("Unsupported retrieval policy version")
    if mode not in ("all", "auto", "manual", "focused", "fast"):
        raise ValueError("Unsupported retrieval policy mode")
    expected = {"version", "mode", "threshold"} if mode == "manual" else {"version", "mode"}
    if set(value) != expected:
        raise ValueError("Invalid retrieval policy fields")
    if mode == "all":
        return None
    normalized = {"version": 1, "mode": mode}
    if mode == "manual":
        threshold = value["threshold"]
        if type(threshold) not in (int, float) or not -1 <= threshold <= 1 or not math.isfinite(threshold):
            raise ValueError("Retrieval threshold must be a finite number in [-1, 1]")
        normalized["threshold"] = 0.0 if threshold == 0 else float(threshold)
    return normalized


def _decision_score(score):
    if type(score) not in (int, float) or not -1 - 1e-5 <= score <= 1 + 1e-5 or not math.isfinite(score):
        raise ValueError("CLAP similarity must be finite and within [-1, 1] with 1e-5 roundoff tolerance")
    return max(-1.0, min(1.0, score))


def summarize_scores(semantic, automatic):
    scores = [_decision_score(score) for _, score in semantic]
    center = median(scores) if automatic else None
    deviation = median(abs(score - center) for score in scores) if automatic else None
    return scores, center, deviation


def apply_retrieval_policy(ranked, keyword, semantic, policy, *, mode, has_query, semantic_failed=False, _summarize=None, _filter=None):
    normalized = normalize_retrieval_policy(policy)
    requested_mode = normalized["mode"] if normalized is not None else "all"
    diagnostics = {
        "version": 1,
        "algorithm": "clap-tail-v1",
        "scoreDomain": "clap_similarity",
        "requestedMode": requested_mode,
        "applied": False,
        "reason": "all_candidates",
        "threshold": None,
        "candidateCount": len(ranked),
        "semanticCandidateCount": len(semantic),
        "semanticAcceptedCount": len(semantic),
        "keywordCandidateCount": len(keyword),
        "acceptedCount": len(ranked),
        "excludedCount": 0,
        "keywordRetainedBelowThreshold": 0,
    }
    if normalized is None:
        return ranked, diagnostics
    if mode == "keyword":
        diagnostics["reason"] = "keyword_only"
        return ranked, diagnostics
    if not has_query:
        diagnostics["reason"] = "browse"
        return ranked, diagnostics
    if semantic_failed:
        diagnostics["reason"] = "semantic_unavailable"
        return ranked, diagnostics
    if not semantic:
        diagnostics["reason"] = "no_semantic_candidates"
        return ranked, diagnostics

    scores, center, deviation = (_summarize or summarize_scores)(semantic, requested_mode in ("auto", "focused"))
    if requested_mode in ("auto", "focused"):
        diagnostics["distribution"] = {"count": len(scores), "median": center, "mad": deviation}
        if len(scores) >= 32:
            threshold = min(1.0, max(0.20, center + 3 * 1.4826 * deviation))
            diagnostics["reason"] = "auto_distribution"
        else:
            threshold = 0.20
            diagnostics["reason"] = "auto_small_sample"
    elif requested_mode == "fast":
        threshold = 0.20
        diagnostics["algorithm"] = "clap-fast-v1"
        diagnostics["reason"] = "fast_threshold"
    else:
        threshold = normalized["threshold"]
        diagnostics["reason"] = "manual_threshold"

    semantic_ids = {file_id for (file_id, _), score in zip(semantic, scores) if score >= threshold}
    accepted_ids = semantic_ids
    if mode == "hybrid":
        keyword_ids = {file_id for file_id, _ in keyword}
        diagnostics["keywordRetainedBelowThreshold"] = len(keyword_ids - semantic_ids)
        accepted_ids = semantic_ids | keyword_ids
    filtered = _filter(ranked, accepted_ids) if _filter is not None else [row for row in ranked if row[0] in accepted_ids]
    diagnostics.update({
        "applied": True,
        "threshold": threshold,
        "semanticAcceptedCount": len(semantic_ids),
        "acceptedCount": len(filtered),
        "excludedCount": len(ranked) - len(filtered),
    })
    return filtered, diagnostics


def apply_result_limit(ranked, diagnostics, policy):
    normalized = normalize_retrieval_policy(policy)
    if (normalized is None or normalized["mode"] not in ("focused", "fast")
            or diagnostics["reason"] in ("keyword_only", "browse")):
        return ranked
    diagnostics["matchedBeforeLimit"] = len(ranked)
    diagnostics["resultLimit"] = 2000
    limited = ranked[:2000]
    diagnostics["acceptedCount"] = len(limited)
    diagnostics["excludedCount"] = diagnostics["candidateCount"] - len(limited)
    return limited

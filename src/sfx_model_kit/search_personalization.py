"""Independent usage prior; proprietary native personalization weights are unknown."""

from __future__ import annotations

import sqlite3


PERSONALIZATION_POLICY = "usage-prior-v1"


def personalize_rankings(
    connection: sqlite3.Connection,
    ranked: list[tuple[int, float | None]],
    mode: str,
) -> list[tuple[int, float | None]]:
    """Rerank unique candidates using the independent ``usage-prior-v1`` policy.

    The caller supplies finite, nonnegative RRF scores for relevance searches;
    semantic/BM25 scores and explicit browse sorts remain the caller's concern.
    Invalid modes and duplicate IDs raise ValueError before any SQL. Neutral,
    empty, or partly unscored rankings return unchanged without reading usage.

    Play/copy/drag/export contribute 1/2/2/3 per event, plus 2 per favorite.
    Boost/demote multiply by 1 +/- 0.15 * usage / (usage + 5), then sort by
    descending adjusted score and ascending file_id. If no candidate has usage,
    return the original list, including its tie order and exact score objects.
    Candidates without usage retain their original score objects even when
    other candidates move. The input list and database are never modified.

    One read-only aggregate covers only the existing history/favorites tables,
    independent of candidate count; no catalog reads or candidate-ID SQL lists.
    """
    if mode not in ("neutral", "boost", "demote"):
        raise ValueError("Invalid personalization mode")
    candidate_ids = {file_id for file_id, score in ranked}
    if len(candidate_ids) != len(ranked):
        raise ValueError("Duplicate candidate file_id")
    if mode == "neutral" or not ranked or any(score is None for file_id, score in ranked):
        return ranked

    usage_by_file = {
        file_id: usage
        for file_id, usage in connection.execute(
            """
            SELECT file_id, SUM(weight)
            FROM (
                SELECT file_id, CASE action
                    WHEN 'play' THEN 1
                    WHEN 'copy' THEN 2
                    WHEN 'drag' THEN 2
                    WHEN 'export' THEN 3
                END AS weight
                FROM interaction_history
                WHERE action IN ('play', 'copy', 'drag', 'export')
                UNION ALL
                SELECT file_id, 2 AS weight FROM favorites
            )
            GROUP BY file_id
            """
        )
        if file_id in candidate_ids
    }
    if not usage_by_file:
        return ranked

    adjustment = 0.15 if mode == "boost" else -0.15
    personalized = []
    for ranking in ranked:
        file_id, score = ranking
        usage = usage_by_file.get(file_id, 0)
        if usage:
            factor = usage / (usage + 5)
            personalized.append((file_id, score * (1 + adjustment * factor)))
        else:
            personalized.append(ranking)
    return sorted(personalized, key=lambda ranking: (-ranking[1], ranking[0]))

"""Recovered four-beam decoding; native equal-score ordering is unverified."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


VERSION = "native-four-beam-v1"
TIE_POLICY = "low-index-native-order-unverified"
BEAMS = 4
SENTINEL = np.float32(-1e9)


@dataclass
class _BeamState:
    live: list[list[int]]
    live_scores: np.ndarray
    live_lengths: list[int]
    finished: list[list[int]]
    finished_scores: np.ndarray
    flags: list[bool]
    finished_lengths: list[int]


def _initial_state(start_id: int) -> _BeamState:
    return _BeamState(
        [[start_id] for _ in range(BEAMS)],
        np.array([0, SENTINEL, SENTINEL, SENTINEL], dtype=np.float32),
        [0] * BEAMS,
        [[start_id] for _ in range(BEAMS)],
        np.full(BEAMS, SENTINEL, dtype=np.float32),
        [False] * BEAMS,
        [0] * BEAMS,
    )


def _log_softmax(logits: np.ndarray, exp_terms=None) -> np.ndarray:
    """Preserve f32 differences, math.exp, sequential f64 addition, and f32 output."""
    with np.errstate(over="ignore", invalid="ignore"):
        values = np.asarray(logits, dtype=np.float32)
    if values.ndim != 1 or not values.size:
        raise ValueError("Logits must be a nonempty vector")
    maximum = np.max(values)
    if not np.isfinite(maximum) or np.isnan(values).any():
        raise ValueError("Logits need a finite maximum and no NaN or positive infinity")
    with np.errstate(over="ignore"):
        differences = np.subtract(values, maximum, dtype=np.float32)
    terms = (np.fromiter(map(math.exp, differences.tolist()), dtype=np.float64, count=values.size)
             if exp_terms is None else exp_terms(differences))
    np.cumsum(terms, dtype=np.float64, out=terms)
    total = float(terms[-1])
    denominator = math.log(total) + float(maximum)
    with np.errstate(over="ignore"):
        return (values.astype(np.float64) - denominator).astype(np.float32)


def _prepare_scores(
    logits: np.ndarray, total_length: int, eos_id: int, pad_id: int, exp_terms=None
) -> np.ndarray:
    rows = []
    for row in logits:
        scores = _log_softmax(row, exp_terms)
        scores[pad_id] = -np.inf
        if total_length == 127:
            scores[:] = -np.inf
            scores[eos_id] = 0
        rows.append(_log_softmax(scores, exp_terms))
    return np.asarray(rows, dtype=np.float32)


def _rank_top(scores: np.ndarray, count: int) -> list[int]:
    """Select exactly as a descending full sort with low-index ties."""
    values = np.asarray(scores, dtype=np.float32)
    count = min(count, len(values))
    if count <= 0:
        return []
    if count == len(values):
        selected = np.arange(len(values))
    else:
        threshold = np.partition(values, len(values) - count)[len(values) - count]
        better = np.flatnonzero(values > threshold)
        tied = np.flatnonzero(values == threshold)[: count - len(better)]
        selected = np.concatenate((better, tied))
    return selected[np.lexsort((selected, -values[selected]))].tolist()


def _retain_finished(
    state: _BeamState,
    candidates: list[list[int]],
    raw_scores: np.ndarray,
    candidate_flags: list[bool],
    candidate_lengths: list[int],
    denominator: int,
) -> None:
    eligible = [bool(flag and rank < BEAMS) for rank, flag in enumerate(candidate_flags)]
    normalized = np.divide(raw_scores, np.float32(denominator), dtype=np.float32)
    penalties = np.array([0 if flag else SENTINEL for flag in eligible], dtype=np.float32)
    merged_scores = np.concatenate(
        (state.finished_scores, np.add(normalized, penalties, dtype=np.float32))
    )
    merged_sequences = state.finished + candidates
    merged_flags = state.flags + eligible
    merged_lengths = state.finished_lengths + candidate_lengths
    chosen = _rank_top(merged_scores, BEAMS)
    state.finished = [merged_sequences[index].copy() for index in chosen]
    state.finished_scores = merged_scores[chosen]
    state.flags = [merged_flags[index] for index in chosen]
    state.finished_lengths = [merged_lengths[index] for index in chosen]


def _should_continue(
    state: _BeamState,
    candidate_flags: list[bool],
    denominator: int,
    max_total_length: int,
) -> bool:
    best_live = np.float32(state.live_scores[0] / np.float32(denominator))
    worst_finished = min(state.finished_scores)
    score_gate = any(
        best_live > (worst_finished if flag else SENTINEL) for flag in state.flags
    )
    return bool(score_gate and not all(candidate_flags) and denominator + 1 < max_total_length)


def _finish_flags(sequences: list[list[int]], eos_id: int, reached_cap: bool) -> list[bool]:
    flags = []
    for sequence in sequences:
        if not sequence:
            raise ValueError("Native finish helper rejects an empty sequence")
        flags.append(bool(sequence[-1] == eos_id or reached_cap))
    return flags


def _content_ids(sequence: list[int], start_id: int, eos_id: int, pad_id: int) -> list[int]:
    """Apply the whole-vector special-ID filter recovered at 0x142F59F30."""
    special_ids = {start_id, eos_id, pad_id}
    return [token_id for token_id in sequence if token_id not in special_ids]


def decode(
    decoder,
    encoder_hidden: np.ndarray,
    start_id: int,
    eos_id: int,
    pad_id: int,
    max_length: int = 128,
    exp_terms=None,
) -> list[int]:
    """Return content IDs using native four-beam scoring and score-based stopping.

    The callback receives int64 token IDs shaped (4, current_length) and float32
    hidden states repeated from a single encoder batch. It returns finite logits
    shaped (4, vocabulary_size). Cancellation belongs in the caller's callback.
    Every start, EOS, and PAD ID is removed; text/piece cleanup is external.

    max_length includes the start and final token. The native default is 128;
    smaller bounds apply the recovered cap predicate without forcing EOS early.
    Equal scores use deterministic low-index ordering, not proven native ties.
    """
    if (
        isinstance(max_length, (bool, np.bool_))
        or not isinstance(max_length, (int, np.integer))
        or not 2 <= max_length <= 128
    ):
        raise ValueError("max_length must be an integer between 2 and 128")
    for name, token_id in (("start_id", start_id), ("eos_id", eos_id), ("pad_id", pad_id)):
        if (
            isinstance(token_id, (bool, np.bool_))
            or not isinstance(token_id, (int, np.integer))
            or not 0 <= token_id <= np.iinfo(np.int64).max
        ):
            raise ValueError(f"{name} must be a nonnegative int64 token ID")
    start_id, eos_id, pad_id = int(start_id), int(eos_id), int(pad_id)
    with np.errstate(over="ignore", invalid="ignore"):
        hidden = np.asarray(encoder_hidden, dtype=np.float32)
    if hidden.ndim < 1 or hidden.shape[0] != 1 or not np.isfinite(hidden).all():
        raise ValueError("encoder_hidden must contain one finite encoder batch")
    hidden = np.repeat(hidden, BEAMS, axis=0)
    state = _initial_state(start_id)
    for total_length in range(1, int(max_length)):
        sequences = np.asarray(state.live, dtype=np.int64)
        with np.errstate(over="ignore", invalid="ignore"):
            logits = np.asarray(decoder(sequences, hidden), dtype=np.float32)
        if (
            logits.ndim != 2
            or logits.shape[0] != BEAMS
            or logits.shape[1] <= max(start_id, eos_id, pad_id)
            or not np.isfinite(logits).all()
        ):
            raise ValueError("Invalid decoder logits: need four finite rows covering all special IDs")
        probabilities = _prepare_scores(logits, total_length, eos_id, pad_id, exp_terms)
        cumulative = np.add(probabilities, state.live_scores[:, None], dtype=np.float32)
        flat = cumulative.ravel()
        width = cumulative.shape[1]
        chosen = _rank_top(flat, 2 * BEAMS)
        parents, tokens = zip(*(divmod(index, width) for index in chosen))
        candidates = [state.live[parent] + [token] for parent, token in zip(parents, tokens)]
        lengths = [state.live_lengths[parent] + 1 for parent in parents]
        scores = flat[chosen]
        flags = _finish_flags(candidates, eos_id, total_length + 1 >= max_length)
        penalties = np.array([SENTINEL if flag else 0 for flag in flags], dtype=np.float32)
        masked_live = np.add(scores, penalties, dtype=np.float32)
        alive = _rank_top(masked_live, BEAMS)
        state.live = [candidates[index].copy() for index in alive]
        state.live_scores = masked_live[alive]
        state.live_lengths = [lengths[index] for index in alive]
        _retain_finished(state, candidates, scores, flags, lengths, total_length)
        if not _should_continue(state, flags, total_length, max_length):
            returned_length = min(len(state.finished[0]), max(state.finished_lengths, default=0) + 1)
            return _content_ids(state.finished[0][:returned_length], start_id, eos_id, pad_id)
    raise RuntimeError("Native beam stop rule did not terminate at the length bound")

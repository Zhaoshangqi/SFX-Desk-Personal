# Independent retrieval review: historical RED evidence

Date: 2026-09-08. Project: `E:\zhaoshangqi\AI\soundseeker-model-kit`.

This report preserves streamed pre-fix evidence. It is not a GREEN result for the parent's subsequent `strict_scores` / `InvalidSimilarity` fix. No production files were edited by the reviewer.

## Completed test sessions

| Session | Selected cases | Streamed result | Interpretation |
| --- | ---: | --- | --- |
| 9141 | 36 | 29 passed, 7 failed in 964.73s | Seven confirmed pre-fix contract failures. |
| 3649 | 6 | 3 passed, 3 failed, 36 deselected in 231.14s | One additional confirmed failure; two reviewer assertions incorrectly read pending-only history after flush. |
| 12990 | 2 | 2 passed, 40 deselected in 95.21s | Corrected external-reference assertions use committed history from `organization.summary()`. |

Final accounting across 42 distinct cases: **34 passed, 8 confirmed RED cases**, all eight from the same upstream-clamping root cause. The two corrected reviewer assertion failures are not production findings.

All three owned test sessions completed with explicit exit results. A subsequent empty-stdin status check found no active process for session IDs 9141, 3649, and 12990. No parent test/native sessions were inspected or controlled.

The runs used the project `.venv\Scripts\python.exe`, `-B`, `pytest tests/test_retrieval_review.py`, and `-p no:cacheprovider`, with explicit E-drive basetemp directories under `E:\zhaoshangqi\AI\.tmp\retrieval-review-*`. Original output was streamed, not saved as a full raw log. This file is a bounded transcription of the results, not a fabricated full transcript. `scripts/dev-env.ps1` was sourced for commands after the environment reminder; it was not sourced for those earlier test launches.

## Confirmed P2 finding

Before the parent's fix, `src/sfx_model_kit/vector_search.py:100` used `np.fmax(selected_scores, -1)` before policy validation. It converted NaN and negative infinity to -1, clipped negative out-of-range similarities, and overwrote negative numerical roundoff. The gate therefore could neither reject those invalid original scores nor preserve negative raw roundoff. This clamping predates the gate, but violates its enabled-policy integration contract.

Read-only probe against an already completed synthetic fixture:

| Float32 query component | Scores reaching the gate | Manual threshold -1 outcome |
| --- | --- | --- |
| NaN | [-1.0, -1.0] | Admitted 2; no validation error. |
| -Infinity | [-1.0, -1.0] | Admitted 2; no validation error. |
| -1.0000200271606445 | [0.0, -1.0] | Admitted 2; no validation error. |
| -1.000000238418579 | [0.0, -1.0] | Negative raw roundoff lost. |
| 1.0000200271606445 | [1.0000200271606445, 0.0] | ValueError, positive control. |

This is also reachable without a malformed query: the import accepts a synthetic vector of norm 1.00002, and a unit-length negative query produces an out-of-range negative similarity that the pre-fix path silently admits. The corresponding positive unit-query control rejects the score.

Confirmed failing cases in `tests/test_retrieval_review.py`:

- `test_real_vector_path_rejects_invalid_scores_before_snapshot_or_history`: `nan`, `negative-infinity`, and `below-range`, each under `auto` and `manual` (6 cases). Stream: `Failed: DID NOT RAISE <class 'ValueError'>`.
- `test_real_vector_roundoff_preserves_unclipped_raw_output[negative-roundoff]` (1 case). Stream: `assert -1.0 == -1.000000238418579`.
- `test_accepted_import_with_unit_query_still_rejects_out_of_range_similarity[negative]` (1 case). Stream: `Failed: DID NOT RAISE <class 'ValueError'>`.

## Requested missing checks: verified PASS before the fix

- Cancellation during the gate and a real policy NaN validation error: no request commit, history acceptance, snapshot publication, or eviction of an already-full snapshot cache.
- Nested distribution diagnostics remain unchanged across page-response mutations; paging does not rerun retrieval/models or write search history.
- Auto/manual saved backup round trips in merge and replace modes, including legacy omission, internal references, external references, signed-zero normalization, and invalid-policy rejection.
- Prepared external references with no text query execute auto/manual gating and retain committed policy history without loading a model or source audio.
- Mixed frozen legacy and new-policy journals reopen/retry in pending, failed, and committed states without changing canonical event JSON, signatures, timestamps, or receipt identity.
- Full-fusion survivor scores/order, explicit sort and personalization, scoped auto populations, empty descendants, expired scope, and lexical fallback.

## Frozen handoff

The reviewer updated only `_semantic` mocks in `tests/test_retrieval_review.py` to accept keyword `strict_scores=False`. The fusion mock asserts legacy/gated calls are `[False, True]`; the enabled-policy fallback mock requires `True`; population mocks check the flag remains boolean. The fail-on-paging mock accepts the keyword without weakening its unconditional failure.

The parent owns production fixes and the full 42-case rerun. The reviewer does not claim post-fix GREEN. No further reviewer tests are running.

Historical pre-fix SHA-256 values:

- `vector_search.py`: `0CAB370885937B3A1AD362EC9B1D5FE9C77DAA1D146416CEB5F228EEEE04DC53`
- `desktop_service.py`: `5626885A06ADC4066C0C9F5633A0068730F744671EBC6240710E58FDBA6191FC`
- `retrieval_policy.py`: `E2BFE4DBC2B44AEE5E19D3D6AAEB40357100A8D996DC78B128B5460537C054E4`

The existing catalog report was read, not rerun: 34 scenarios, 24 complete legacy fingerprints, and 58 exact subsets with stable page diagnostics; it reports no source-audio reads or human relevance labels. The independent policy is not claimed to reproduce SoundSeeker's unknown formula or perceptual relevance. R0-R9 and final quality/fidelity gates remain outside this review's completion claim.

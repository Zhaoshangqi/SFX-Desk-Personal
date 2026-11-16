# Full-result scaling continuation

## Scope and safety

The default remains complete exact search. No top-2000 truncation, approximate index activation, production scan, data replacement or running-desktop restart is part of this change. A bounded candidate experiment must not be presented as complete result counts, full exports or equivalent refinement scope.

## Changes under verification

- Multi-generation vector merging uses integer-ID array grouping, maximum aggregation and stable sorting. Nonfinite legacy behavior falls back to the original loop. Duplicate signed-zero ties preserve the original score bits.
- Large numeric hybrid fusion has a separately tested float64 implementation; unsupported or small inputs use the existing pure oracle. Ranking policy and lexical-only cap are unchanged. Service-level measurements determine its release suitability; a component-only speedup is insufficient.
- Experimental candidate quality now validates both top-100 and the requested result depth, per-query recall and complete eligible-row coverage, bound to independently supplied representative evidence. Legacy reports cannot enable the new gate. This is not a production integration claim.

## Verification so far

- Combined wiring, pure/accelerated ranking, merge and vector contract/scores: **207 passed, 3 skipped**. The skipped tests are opt-in component benchmarks.
- Vector merge/cache/bounded-work/contract run: **80 passed** (overlaps the combined suite; do not add counts).
- Full session/cancellation/page suite: **19 passed, 2 failed**. Both failures use incompletely constructed `DesktopService.__new__` fixtures: one lacks `data_root` during trace logging, one lacks `model_verification_restart`. Extracted shipped v11 code confirms both relevant implementation paths are unchanged. This is not a fully green suite.
- Synthetic full-result merge benchmark, 238,142 / 500,000 / 1,000,000 rows: baseline medians **270 / 599 / 1,305 ms**, current **157 / 281 / 687 ms**, exact list/score/order parity. Evidence: `.cache/scalable-v12-merge.json`. This excludes SQL, model inference, mixed ranking, snapshot construction and UI.
- Integrated source search/session/page tests: **22 passed**. Cancellation cases with fully constructed fixtures: **5 passed, 2 explicitly deselected** (the two documented fixture failures). Focused final merge tests: **13 passed**.
- Independent merge review found a cancellation gap in the nonfinite fallback. A failing regression reproduced it; bounded 4096-row checkpoints and pre-return checks fix it. Reviewer retested the fix and found no additional issue in that focused review.
- Combined candidate/merge/fusion/wiring check with isolated optional USearch runtime: **185 passed, 3 opt-in benchmarks skipped**.

## Candidate-depth experiment (not release activation)

The existing 238,142-vector, selected 20-English-query fixture was remeasured using 4096 candidates and requested depth 2000. Mean Recall@2000 was **99.94%**, minimum per-query **99.65%**, and Recall@100 **100%**. Warm candidate lookup plus exact candidate rerank p50 was **13.42 ms**. Evidence: `.cache/scalable-candidate-depth2000-20260922-report.json`.

This selected set remains non-representative: `usable=false`, `gate_reason=quality_unavailable`. These are vector-only diagnostic timings, excluding scope validation, mixed ranking, translation, models, snapshots and UI. No default activation or end-to-end claim follows from these results.

## Isolated complete-service measurements

The baseline is the same service with original merge/fusion hooks, not an entire old packaged release. Saved English embeddings exclude translation/model inference. Cold means a fresh service and empty application restart caches, not cold OS pages. Synthetic metadata uses two disjoint mappings of the existing million-row vector file; it is not a real million-file audio collection.

| Catalog | Query | Baseline warm median | Optimized warm median |
|---|---|---:|---:|
| Current 238k | armor | 902 ms | 631 ms |
| Current 238k | sword ringing | 942 ms | 945 ms |
| Synthetic 500k | armor | 3305 ms | 3045 ms |
| Synthetic 500k | sword ringing | 4251 ms | 2662 ms |
| Synthetic 1m | armor | 8542 ms | 6119 ms |
| Synthetic 1m | sword ringing | 7648 ms | 3396 ms |

Current-catalog measurements use six warm samples per variant across two alternating-order process rounds. Synthetic measurements use three warm samples per variant. **64/64 searches produced byte-identical complete snapshot rows, and all history drains succeeded.** Not every query improved. Fresh-service current-catalog cold latency remains approximately 11–13 seconds with empty application caches; no cold-start speedup or constant-time guarantee is claimed.

Evidence: `.cache/scalable-service-current-repeat-20260922/report.json`, `.cache/scalable-service-scale-20260922/report.json`. Reproducible script: `scripts/benchmark_scalable_service.py`; its seven isolation/resume/smoke self-tests passed. Read-only shared vector fixtures and copied private SQLite profiles were used, not the production service/data.

## Packaged release

Package: `portable-candidates/full-search-20260922-v12/SFX Desk Personal`. The unchanged v11 desktop frontend/model resources were reused; the GPU worker was rebuilt from current source. No new frontend build or native UX acceptance is claimed.

- Worker build passed: `.cache/scalable-v12-worker-build.log`.
- Packaged source-code signatures matched current `desktop_service`, `vector_search`, `native_rank_accelerated` and `native_rank`: `.cache/verify_v12_revision.py`.
- Packaged history persistence, paging, refinement and three-process restart passed: `.cache/search-tree-verifier-4c6e0c52-6b09-4eae-9db1-b1cbddbfc39a/report.json`.
- Actual CUDA provider, two successful vector/UCS writes, corrupt-file skip and semantic search passed with worker exit 0: `.cache/gpu-worker-qa-38027d647b/report.json`.
- Desktop SHA256: `9F6A7543280724444BB12DBF15FD7DE4E631165F65DA2077F2B4C0353FD2EF79`.
- Worker SHA256: `BC420FBF7F0B7A7E8CE2CFF2C4AEF500F9A53DAA484B9765A1E20831C730BAA5`.
- Full package hashes and v11 launcher backups: `.cache/full-search-v12-release`.
- Both official launchers now target v12. Data location still references `personal-data/default`; existing data, running processes and scan state were not changed. v11 package retained for rollback.

## Remaining work

Million-item native UI latency, representative approximate mixed-search quality and a provisional first-page protocol remain unverified. Full-result snapshot and cold eligibility/catalog work still scale with library size; this release must not be described as completing all scalability goals. ANN stays experimental rather than silently truncating complete results. This package is a local upgrade referencing the existing data location, not a new clean cross-machine distribution.

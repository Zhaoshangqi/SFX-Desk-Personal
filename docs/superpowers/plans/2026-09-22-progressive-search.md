# Progressive Search Implementation Plan

**Goal:** Complete the four approved improvements: long-tail diagnostics, independent startup warmup, truthful early results, and a bounded ANN preview accelerator for growing catalogs.

**Architecture:** Keep the exact search as the sole authority for final ranking, counts, history, facets, refinement and export. An optional progress token exposes bounded provisional rows before final response; approximate rows are visibly labelled and never published as snapshots. Build immutable per-generation ANN artifacts in background, exact-rerank their bounded candidate union, include small unindexed generations exactly, and fall back to normal exact search on unavailable, stale or invalid artifacts. This improves time to useful results, not the asymptotic cost of a requested complete exact result.

**Tech Stack:** Existing Python/SQLite/NumPy/USearch worker, React/TypeScript/Tauri desktop. All work and dependencies remain on E:. No production restart, scanning, database mutation or model modification during acceptance.

## Ownership and steps

1. Completed: source/contract inspection and regression-first implementation.
   - Diagnostics worker owns search_timing.py and diagnostic helper/tests: bounded slow-stage stack evidence without query contents; logging failures cannot block searches. Inspect history/lexical stalls without claiming an unproven root cause.
   - Warmup worker owns search_warmup.py and the warmup methods of desktop_service.py only: independent catalog/model lanes, cancellation, foreground priority, clean close. Main owns other desktop_service sections.
   - Candidate worker owns new ANN preview manager and tests, candidate_index.py optional preview API only if needed: per-generation file/mapping/model binding, bounded builds, incremental refresh, candidate limits, corruption/failure fallback, no synchronous foreground builds. Existing authoritative quality gate must remain intact.
   - Main owns progress registry, service hooks, scheduler polling method and frontend integration; preview does not create history/snapshots or claim a total.
2. Completed: integrated components, cancellation/stale-column tests and UI-only provisional state. Final success replaces it; cancellation/failure clears it. No preview-based full actions. Integrated backend 97 passed, frontend 25 passed, broader backend 160 passed/3 skipped; final source and full exact parity rerun remains step 3.
3. Completed: real isolated catalog ANN recall/time-to-preview checks plus final exact parity; malformed/stale/missing artifacts, incremental additions and no-backend fallback. Initial 4096 budget had limited value; measured 1024 budget improves provisional cost, while complete exact results remain unchanged. Review fixes unify delta budget, preflight dependencies/backoff failures and chunk background mapping reads. Twenty English queries are not representative certification.
4. Completed: built matching worker/desktop; verified 20 packaged source modules, real frozen native ANN/progressive protocol, GPU/corrupt-file handling and three-process history restart. Preserved v13 rollback and promoted both launchers after acceptance; existing app/data untouched. Broader UI suite had three timeout/related failures that passed unchanged isolated reruns; this remains a documented limitation, not a full-suite-green claim. Native UI/audition acceptance is explicitly deferred to normal user launch.

## Progressive contract

`search(..., progress_id=<bounded unique string>)` retains existing final response. `search_progress(progress_id)` is lightweight, unscheduled status polling, safe while search lane is occupied. Payload: version=1, state (pending/running/provisional/complete/cancelled/failed/missing), revision, stage, results (max 200 records), approximate boolean; total is null until authoritative completion and no sessionId/historyReceipt is exposed. Token collision/reuse must not allow old work to overwrite a newer request. Registry is bounded and TTL-pruned; cleanup on failure/cancel/close.

UI enables only when health capability progressiveSearch=1, polls one request at a time, checks column/request lifetime before applying updates, displays temporary approximate/finalizing rows separately from durable result state, disables full-result actions until final response, and supports old workers without the capability.

## Acceptance boundaries

Unit/build/backend evidence is not native UI listening/visual acceptance. Capture actual timing stages and bounded stack samples for long waits instead of calling all stalls solved. Native inference cannot be forcibly preempted. ANN preview may omit or reorder relevant items; final exact completion remains mandatory and its results must match the existing implementation. Record first artifact build cost separately from warm preview latency.

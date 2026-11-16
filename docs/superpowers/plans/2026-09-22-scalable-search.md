# Scalable search implementation plan

User approved the five-part speed iteration: first-page responsiveness, bounded candidates with exact reranking, incremental libraries, startup warmup and foreground priority. No result quality claim or production switch before verification.

## Architecture and contracts

Keep the full exact-search path for complete counts, manual/automatic thresholds, alternate sorts, full export and durable result snapshots. An approximate index is an accelerator, not a replacement for these contracts: its candidate count cannot be called the library result count. Missing/stale/failed-quality indexes must fall back to exact search. New vectors must not disappear while an index is rebuilding.

Separate changes by ownership: main agent owns vector search/service integration and benchmarking; frontend worker owns result display/thumbnail scheduling; background worker owns warmup/scan scheduling; candidate worker owns a new isolated index module and tests. All work uses E-drive isolated fixtures. No production scanning or process restart.

1. Completed: identified whole-generation work for sparse scopes, useless zero-limit warmup products, per-row page queries, foreground thumbnail contention and unbounded accumulation of small scan generations. Frontend already does not await history/facets before presenting rows.
2. Completed: bounded scoped row scoring and stable partial top-k, one batched page metadata query, cooperative warmup/scan checkpoints, pausable thumbnail queue and incremental tiered compaction implemented with failing tests first.
3. Deferred integration: optional standalone USearch module and real-backend tests passed. Real-catalog 238,142-vector/20-query experiment achieved mean Recall@100 99.95%, but is not representative production acceptance. Keep exact complete-result behavior until bounded-result semantics and mixed-search quality gates are settled; optional user preference question has no answer yet. Do not label this as completed ANN integration.
4. Completed for exact-path iteration: source correctness/review regressions and scoped-vector 238k/500k/1m component measurements executed. Million-item full-pipeline latency and ANN integration/quality acceptance remain explicitly deferred with item 3; no constant-time promise.
5. Completed: v11 exact-path, scheduling and incremental-maintenance package passed worker/GPU/restart smoke and packaged-source parity checks. Both official launchers promoted; v10 backups retained. Running production process/data untouched. ANN/provisional-first-page acceptance remains deferred, not described as delivered.

Acceptance: exact results unchanged for exact mode; cancellations and stale requests cannot publish; history/facets do not gate visible results; foreground receives priority between background work units (native calls already running are not preemptible); measure cold/warm separately. ANN quality target Recall@100 >= 0.98 on representative real queries before default activation, with explicit bounded-result semantics. Synthetic size tests are scalability evidence only, not real-query quality evidence.

## Continuation: full-result scalability

Default remains complete results because no explicit top-2000 preference was received. Improve exact execution before changing observable semantics.

1. Completed: batch multi-generation score merge and numeric fusion, maintaining original complete ranking and stable ties. Independent review cancellation gap fixed with a failing regression first.
2. Completed: isolated 238k/500k/1m service-level measurements, 64 full snapshot byte-parity searches. Improvements vary by query; cold starts still slow. Model inference and native UI excluded explicitly.
3. Completed for experiment only: per-query top100/requested-depth/coverage gates; real selected top2000 experiment measured without declaring representative acceptance. ANN remains disabled and not production integrated.
4. Completed: v12 backend package passed packaged-source parity, history/restart and CUDA/corrupt-file checks. Both official launchers switched after verification; v11 package and launcher backups retained. No live process restart or scan resume.

Bounded-result UI/protocol integration remains gated by truthful result/count/export/refinement semantics and measured mixed-search quality. Do not describe an exact-merge improvement as ANN integration.

## Cold-start continuation

1. Completed: measured mapping probes and retained-cache restarts separately. One retained-cache fresh-process search was 1.94s, including 850ms identity signature generation. This is diagnostic attribution, not a paired release improvement or cold-OS measurement.
2. Completed: bounded cold mapping probe, chunked structured snapshot conversion, model/config-bound persistent text embeddings and revision/database-bound persistent identity signatures. Conservative cache misses fall back to original work; no silent stale reuse. Independent lock-order issues fixed with regression tests.
3. Completed: 164 targeted final tests and eight full-result service parity/history checks passed. v13 GPU worker build, eleven-module packaged parity, three-process history/restart and actual CUDA/corrupt-file checks passed. Both official launchers promoted; v12 rollback retained and no live restart. An earlier history-drain timeout is recorded, not erased; subsequent diagnostic and sequential repeat passed.

Keep full-result semantics unchanged. A scope-probe microbenchmark is not an application cold-start speedup.

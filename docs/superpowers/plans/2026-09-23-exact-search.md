# Exact search follow-up

User requirement: preserve the previous complete candidate retrieval, score formulas, thresholds and ordering. Do not trade recall for speed.

1. Complete: measure full focused searches with fresh translation/embedding caches and fingerprint all retained snapshot rows, not only the displayed page.
2. Complete: avoid reading FTS stored file IDs when the verified row ID already identifies the same file. Preserve the original BM25 expression, ORDER BY and LIMIT.
3. Complete: use an internal numeric fusion entry point for SQLite-int64/vector-search numeric output, retaining finite validation and the shared formula; defer sorting until after unchanged threshold filtering for focused/auto/manual policies. Generic callers retain scalar validation and fallback behavior.
4. Complete: verify score-bit/order parity against the pure oracle and real-catalog snapshots; remove approximate strategy from new desktop search controls while retaining honest old-history labeling.
5. Complete: build and verify v20, then update project launchers without restarting user processes or modifying production data.

The initial sort-only experiment did not demonstrate stable end-to-end gains. Benchmark variation and model first-use latency must not be attributed to sorting. No universal subsecond promise, no full-library-size-independent exact-compute promise, no native UI acceptance from backend tests.

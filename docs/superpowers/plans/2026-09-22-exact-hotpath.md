# Exact search hot-path implementation

Approved by the user: begin the next speed iteration. Preserve production data and keep the running release unchanged until acceptance.

## Design and scope

Current first-page delivery already does not await history-tree persistence. Recorded warm search spends about 1009 ms in lexical search, 478 ms in scope and 416 ms in vectors, versus 226 ms in snapshot preparation. First reduce these real prerequisites without changing result contracts. Do not introduce provisional sessions or claim an ANN implementation in this milestone.

- Weighted FTS5 `rank` ordering was tested and rejected: it was slower on five of six real-catalog queries. Keep the original SQL. Avoid writing identical restart verification proofs on every search instead.
- Promote validated primary-selection disk cache entries into the existing bounded RAM cache; check RAM before disk. Retain revision invalidation.
- Reuse validated generation mappings to determine relevant generations in memory. Query SQLite only for unknown or revision-changed mappings. Never assume all libraries belong to the search scope.
- Preserve exact counts, complete snapshots, sorting, result-within-result, cancellation and export contracts.
- Benchmark isolated/read-only data. No service constructor on live production data, no scan resume or process replacement.

## Tasks

1. Completed: failing tests observed for redundant proof publication, restart-selection RAM promotion, warm mapping lookup elimination, and tiny-scope dispatch.
2. Completed: implemented the three cache-path changes; initial 128 primary-cache and 27 vector/lexical regressions passed. Final expanded verification follows.
3. Completed: read-only component and isolated full-snapshot comparisons passed; reject rank-SQL experiment and restore tiny-scope SQL path. Timings and evidence boundaries recorded in the verification document.
4. Completed: 247 expanded tests and 15 final lexical/restart tests passed; worker build succeeded. Separate v9 candidate passed isolated packaged GPU/corrupt-file smoke (report gpu-worker-qa-710d30b8cb); production launchers unchanged. Native UI and production switch deferred pending approval; broader ANN and provisional-first-page milestones remain explicitly deferred above.

Deferred explicitly: first-page asynchronous protocol, approximate candidates plus exact reranking, bounded delta index and million-scale acceptance. Those need their own correctness and quality gates; this exact-path milestone is not the full scalability solution.

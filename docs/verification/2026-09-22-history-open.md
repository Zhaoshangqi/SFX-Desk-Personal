# History status batching v16

## Scope and evidence

v15 watchdog evidence placed some long waits in SQLite history operations. Source inspection found that every journal write opened a read-only probe and then a separate write connection. A trial removed the probe and passed ordinary regression tests, but additional crash/WAL coverage proved this unsafe: closing a write connection after rejecting an unsupported journal can checkpoint its orphaned WAL. The optimization was rejected, the read-only guard restored, and the unpromoted `history-open-20260922-v16` candidate must not be used. Test evidence: `.cache/v16-orphan-wal.log`.

The accepted design instead batches status receipt reads. Previously selected receipts caused one SELECT per ID, while outstanding receipts caused one ID query plus one SELECT per event. Now each nonempty request uses one event SELECT, retaining requested order, existing duplicate removal, unknown receipt semantics and transactional validation. Counts and durability remain unchanged. No connection pool, schema/ranking changes, asynchronous durable receipts or production data modifications.

## Verification

- Rejected trial: `.cache/v16-history-red.log`, `.cache/v16-history-green.log`, `.cache/v16-race-green.log`. Ordinary checks passed but do not override the subsequent WAL failure.
- Rejected candidate's packaged history gate also exceeded its 2-second response limit: `.cache/v16-package-history.log`. No time limit was relaxed and this is not represented as a pass.
- Batch red test: `.cache/v16b-batch-red.log`, 2 failed / 1 passed. Query-count failures for full and selected receipts, with matching result contents.
- Final regression: `.cache/v16b-history-green.log`, 81 passed in 179.03 seconds. This includes the orphaned-future-WAL regression that rejected the earlier trial, missing-file safety, transaction-boundary mutations, status parity/query counts, process crash recovery and desktop service.
- Replacement package gates passed: `.cache/v16b-package-parity.log` (21 modules); `.cache/history-verifier-dd331476-3f93-4849-b592-10c4b9354e8c/report.json` (five scenarios, ten isolated processes, crash and lost-response recovery, retry); `.cache/progressive-package-qa-b8e45cd756/report.json` (progressive/exact parity); `.cache/gpu-worker-qa-e8c339634f/report.json` (actual CUDA, corrupt-file skip, semantic search, normal exit).

No measured end-to-end latency gain is claimed for this narrow change. Cold model startup, SQLite commit latency and page catalog-open stalls remain separate work. Native UI timing and audition have not been verified this round.

## Release

Both official launchers target `portable-candidates/history-status-20260922-v16/SFX Desk Personal`. The rejected `history-open-20260922-v16` trial is not used. v15 remains available for rollback, with previous launchers and a 379-file SHA256 manifest under `.cache/v16-release`. Worker SHA256: `AA3059F06E82BB35FDDD25C702155C29E5033C51E7E45620E4AC8AE2A85A4C31`. The desktop executable and data-location sidecar are unchanged from v15. No running production app was restarted, and no user indexes, audio or models were changed.

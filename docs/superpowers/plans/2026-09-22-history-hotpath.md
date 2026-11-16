# History contention performance repair

Approved continuation: optimize speed without changing search ranking or live production data.

Evidence: coarse logs contain long validation phases but cannot uniquely attribute them. Source inspection shows saved searches hold a shared tree lock, re-scan the entire persisted result payload budget after every inserted chunk, and wait for the Python lock without cancellation checkpoints. Reproduce these mechanisms before claiming a fix for a particular production stall.

1. Completed: reproduced failing tests for budget checks, preflight capacity rejection, cancellable waits and blocked history reads.
2. Completed: exact preflight, cancellable writer locks, WAL history journal, short initialization lock and independent committed-snapshot readers. Verified uncommitted rows remain invisible and existing DELETE-mode history migrates without result changes.
3. Completed: restore/identity timing boundaries; 109 regression tests passed. Isolated 200,000-row contention benchmark improved 3185.716 to 73.947 ms under an intentionally blocked three-second writer. Budget scans alone save only about 5 ms; total save benchmark showed no stable improvement.
4. Completed: results and limitations recorded in docs/verification/2026-09-22-history-hotpath.md. Deployment deferred: source only, no v10 package or production restart, no resumed scans.

Contracts: retain atomic transactions, all signatures/checksums, strict capacity limits, lost-ack retry and rollback, full snapshots and result-within-result semantics. No schema migration or source audio/vector modification; only the history sidecar journal mode changes. Copying a live history database must use SQLite backup, not just copy the main file, because WAL may contain committed updates. ANN and provisional first-page retrieval remain separate milestones.

# History connection optimization

Continue the approved database-wait optimization without weakening durable receipts, changing ranking or restarting the production app.

Rejected design: a single mode=rw connection passes ordinary tests but checkpoints an orphaned future-version WAL when closed. A real child-process crash fixture proved the regression. Preserve the read-only guard and do not promote that candidate.

Revised design: batch history receipt lookups in one SELECT rather than one query per receipt. Preserve order, duplicates, unknown receipts, validation, transaction snapshots and FULL durability. No pools or schema changes. This reduces status SQL work, not cold model time or commit latency.

1. Completed: regression run failed only the write connection count (1 failed, 3 passed), proving the redundant open. Missing-file checks passed.
2. Completed then rejected: ordinary tests passed, but orphaned-future-WAL safety test failed. Restored the read-only guard. The trial package must not be promoted.
3. Completed: batched receipt reads; 81 regression tests pass, including the previously failing orphaned-WAL safety test. Existing duplicate removal and receipt ordering are unchanged.
4. Completed: rebuilt `history-status-20260922-v16`, verified 21 source modules, packaged history crash/recovery, progressive results and actual CUDA/corrupt-file skip. Both launchers promoted; v15 and launcher backups retained. First-query and end-to-end tail-latency optimization remain deferred, not claimed solved.

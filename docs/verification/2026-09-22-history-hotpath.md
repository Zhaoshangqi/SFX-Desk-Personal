# History restore contention repair — 2026-09-22

## Scope and deployment

Source implementation only. The running v9 desktop, production catalog, vectors, source audio and paused scan jobs were not changed or restarted. A new packaged release and native desktop acceptance remain outstanding.

The coarse production logs show a cancelled 25,006.842 ms validation phase and another 3,762.82 ms validation phase. These logs cannot uniquely attribute the delays to history locking. New `history_restore` and `identity_validation` timing phases separate these costs on future runs.

## Changes

- History reads no longer acquire the Python writer lock. WAL transactions allow reading committed snapshots while an unrelated save is pending; writers remain serialized.
- Initialization remains guarded, with schema and corruption checks before migrating existing history to WAL. If WAL cannot be enabled, the operation reports an error rather than rebuilding or deleting history.
- Waiting for initialization/writer locks now checks request cancellation every 50 ms.
- Exact capacity preflight rejects oversized snapshots before writing chunks. Three budget checks replace checks after every chunk; final authoritative limits and atomic commit remain.
- Full result checksums, member signatures, restart validation, rollback and lost-ack retry semantics remain intact. Ranking and vector scoring are unchanged.

WAL requires a writable local history directory. Live backup must use SQLite backup rather than copying the main database alone. The first history access still performs integrity checking; this change does not eliminate all cold-start work.

## Verification

Final regression command (development runtime, isolated test data):

```powershell
. ./scripts/dev-env.ps1
./.venv/Scripts/python.exe -m pytest tests/test_search_tree_hotpath.py tests/test_search_tree_backend.py tests/test_search_tree_concurrency.py tests/test_search_tree_storage_faults.py tests/test_search_tree_independent_review.py tests/test_search_tree_integration_review.py tests/test_search_timing.py -q
```

Result: **109 passed in 146.04 seconds**. Covers committed/uncommitted visibility, concurrent deletion with a pinned read snapshot, DELETE-to-WAL migration, cancellation, strict byte boundaries, corrupt storage, rollback, lost acknowledgements and separate restore timing.

## Measurement and limitations

`scripts/benchmark_history_contention.py` compares serialized reads against concurrent reads on isolated history containing 200,000 rows. Both implementations use current storage code; the baseline restores the former Python serialization, not an old production binary. A writer commit is deliberately delayed three seconds.

| Mode | Full history load | Writer still waiting when read finished | Rows/signatures identical |
| --- | ---: | --- | --- |
| Serialized | 3185.716 ms | No | Yes |
| Concurrent | 73.947 ms | Yes | Yes |

Evidence: `.cache/history-contention-20260922/report.json`. This measures history loading only, not query translation, embedding, catalog identity revalidation, search or UI rendering. It is a deterministic contention reproduction, not production p95 or proof that the earlier 25-second stall is fully resolved.

The earlier repeated-capacity-check experiment alone did **not** establish an overall saving: three-round medians were 2568.625 ms baseline and 2727.007 ms optimized (`.cache/history-hotpath-20260922/report.json`). Profiling a separate run measured 51 budget checks taking 5.279 ms versus three taking 0.283 ms (`.cache/history-hotpath-profile-20260922/report.json`). The larger whole-save timing variation must not be attributed to those five milliseconds.

## Remaining work

Package and verify the change before an approved desktop switch. Inspect the new timing phases under actual user workloads. Full exact vector search still scales with library size; bounded candidate retrieval and first-page pipeline changes remain separate work and have not been implemented by this repair.

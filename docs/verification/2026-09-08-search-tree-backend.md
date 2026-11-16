# Persistent search tree backend verification

## Ownership and boundary

This increment implements the approved R2 durable-tree contract. It does not complete the full parity plan or certify the original application's behavior. Owned production files are `search_tree.py`, `search_sessions.py`, `desktop_service.py`, `request_scheduler.py`, and the explicitly added `request_context.py`. Owner tests are `test_search_tree_backend.py`, `test_search_tree_storage_faults.py`, and `test_search_tree_concurrency.py`. Parent and independent review tests were read and executed, not edited by this owner.

No installation, branch, commit, desktop control, clipboard action, original-package execution, D-drive write, or source-audio modification was performed. Test catalogues, sidecars, temporary directories, and logs use the project's E-drive `.cache`. The parent separately owns packaged-Worker and native/UI acceptance.

## Implementation

- The lazy `SearchTree` sidecar is `data_root/search-tree.sqlite3`. Construction does not open or initialize it, so malformed sidecar contents do not disable ordinary service construction, search, or unrelated media operations. Tree operations reject unsupported schema, broken references, invalid JSON/types, incomplete chunks, incorrect checksums, and storage errors instead of rebuilding or widening scope.
- Every accepted search captures identities for the final ranked membership inside the original catalog read transaction, using at most 500 selected IDs per SQL batch. It does not construct an all-catalog path dictionary. Saving revalidates those original identities; it never assigns the current asset identity to an old result ID.
- Identity encoding version 2 is SHA256 over `b"sfx-member-v2\0"`, `struct.pack('<qqqII', id, size_bytes, modified_ns, len(library_utf8), len(path_utf8))`, library UTF-8, and path UTF-8. Invalid integer types/ranges and UTF-8 errors are controlled failures. Identity version is recorded in immutable node JSON. This is catalog-member identity, not an audio-content hash: same-path, same-size, same-time audio replacement is not proven detectable, particularly for imported zero timestamps.
- Original `ROW_TYPE` bytes are stored in 4096-row chunks together with aligned 32-byte member signatures and SHA256 chunk checksums. A node checksum binds all ordered chunks to the immutable node header and parent. Diagnostics and authoritative executed options are persisted; private options, signatures, origin binding, and parent binding are not expanded into `SearchResponse`.
- Restoring uses the saved rows without CLAP, translation, re-ranking, or history enqueue. Full membership is checked against one read-only catalog transaction before publication; page hydration uses that transaction. Later pages recheck page members, and refinement checks the full parent in the same transaction used to construct its allowed set. Failed or empty scopes never become unrestricted queries.
- Node binding survives restoration with a fresh live token. A restored parent also carries its precise durable node ID, preventing an equivalent-looking alias from replacing the actual parent. Save receipts are persisted independently of live-session lifetime. Receipt retries verify all stored payload checksums without allocating a restored snapshot or consulting the expired token, and preserve current view state. Receipt confirmation is not a claim that current catalog identity is unchanged; restore performs that separate check.
- Sidecar limits remain independent: 32 nodes, 2,000,000 aggregate rows, and 128 MiB logical payload. Accounting includes UTF-8 JSON, rows, signatures, checksums, identifiers, receipts, active state, and stored integer widths. Add/update operations roll back on capacity failure; there is no automatic ancestor eviction. SQLite file/page/journal overhead is not included in the explicitly logical byte limit. The sidecar uses DELETE journaling and FULL synchronization.
- Tree list/save/update/delete run on the existing maintenance lane. Restore/refine remain scheduled `search` requests on the query lane. `SearchSessions` uses a narrow RLock around its container/limits/publication; array construction, catalog reads, and disk I/O do not hold that lock. An acquired snapshot reference survives LRU removal. Existing 8-session, 2-million-row, 900-second live-cache behavior remains separate.
- `commit_action` holds the request context's cancellation lock across SQLite COMMIT and sets `committed` only after success. A concurrent cancel observes either the pre-commit cancellation or the completed durable outcome; failed SQL COMMIT does not report committed. Existing `commit()` semantics are unchanged. Commit errors are wrapped at the tree commit boundary so the enclosing catalog reader cannot mislabel a write failure.

## TDD and measured evidence

- Parent actual API RED: `.cache/search-tree-parent-red.log` (missing `save_search_node`, 1 failed in 8.96 seconds).
- Owner initial RED: `.cache/search-tree-backend-red.log` (40 failed in 523.92 seconds). A redundant long RED run was stopped only after validating the owned Python PID/start time; `.cache/search-tree-backend-red-interruption.log` records that action. No unrelated process was stopped.
- Storage corruption RED: `.cache/search-tree-storage-red.log` (2 failed, 15 passed); checksum TEXT and missing state leaked TypeError. Versioned binary encoding RED: `.cache/search-tree-encoding-red.log` (1 failed, 17 deselected).
- Independent commit/receipt RED reproduced locally: `.cache/tree-review-fix-red.log` (2 failed, 19 deselected): false committed status on denied SQL COMMIT, and receipt acknowledgment of a corrupt payload.
- Maintenance/atomic-action/narrow-lock RED: `.cache/tree-concurrency-red.log` (6 failed), including an actually blocked next-query response while autosave occupied the query lane.
- Combined storage/concurrency/independent GREEN: `.cache/tree-review-fix-green.log` (46 passed in 102.05 seconds).
- Commit-error classification and cancellation follow-up GREEN: `.cache/tree-commit-fix-green.log` (3 passed, 27 deselected in 76.68 seconds). The owner test regex was not relaxed; production error attribution was corrected.
- The first parent integration run passed 10 tests before encountering an incorrect parent fixture assumption that `wind` matched one row; the fixture legitimately matches two. The parent corrected its test to compare before/after full results. This owner did not modify it.

## Final frozen-source run

At the parent's request, the redundant large combination run was stopped, and final combined backend regression / independent re-review / fresh packaging were handed back to the parent. `.cache/search-tree-backend-final.log` is partial progress, not a GREEN result. `.cache/search-tree-backend-final-interruption.log` records that only the owned Python process, verified by PID/start time/executable, was stopped.

Final lightweight freeze command (after sourcing `scripts/dev-env.ps1`, with `PYTHONIOENCODING=utf-8`):

```text
.venv/Scripts/python.exe -u -B -m pytest tests/test_search_tree_storage_faults.py tests/test_search_tree_concurrency.py tests/test_snapshot_construction.py tests/test_search_snapshot_publication.py tests/test_search_sessions.py::test_snapshot_memory_is_bounded_and_recent_pages_survive_eviction tests/test_request_cancellation.py::test_commit_cancel_is_atomic_and_context_is_thread_local tests/test_request_cancellation.py::test_cancel_after_publication_reports_committed_without_rewriting_result tests/test_request_cancellation_review.py::test_commit_cancel_race_and_actual_thread_context_isolation -q --tb=short -o cache_dir=.cache/pytest-tree-freeze --basetemp=.cache/tree-freeze-temp
```

Result: **42 passed in 10.95 seconds**, exit code 0, `.cache/search-tree-backend-freeze-green.log`. This includes versioned integer/UTF-8 framing, controlled identity errors, corruption and disk-fault paths, atomic commit/cancel outcomes, maintenance/query contention, narrow-lock behavior, byte-exact snapshots, original publication/TTL/LRU contracts, and the existing real-thread commit/cancel race test.

The five production SHA256 values matched before and after that freeze test: `.cache/search-tree-backend-final-before-hashes.log` and `.cache/search-tree-backend-freeze-hashes.log`. This is the first freeze. The parent explicitly reopened the backend on September 9 for the real catalog-lock regression recorded below; the first-freeze hashes are historical, not the revised release hashes.

| Production file under `src/sfx_model_kit` | SHA256 |
|---|---|
| `search_tree.py` | `844458A21644B3075744AB393D3A4FCE1DA6C6A3366EA0ECD3FEA6D9B9AB7DD2` |
| `search_sessions.py` | `CA8DA602E727420B580DADF889710DCF9E93262D622BAE6EFB3C4CEB854734CA` |
| `desktop_service.py` | `3A8D93ED38F0B8CDD50B68D2CAF489E0A5C8D5ABE5F5ED1D6E8BCFE0B9BBE15F` |
| `request_scheduler.py` | `61DC022BC6FC1048874EE83A346F655313321521C54EA1C9C5F4220601A7766E` |
| `request_context.py` | `05891E3455DF481D48EDCA7536EECA97BD77E1F1BCC46544797002D205B22502` |

Parent-owned source Python Worker protocol evidence was read back: `.cache/search-tree-python-protocol.log` and `.cache/search-tree-verifier-86d352b1-a746-44b1-a853-d6207eca8b03/report.json`. The report records three normally exited processes and successful complete ordered rows, duplicate save, view, restart, absent-model, restored page, full-parent refinement, durable subtree deletion, unchanged catalog, and no-extra-root-history checks. This is source Python Worker evidence, not a freshly packaged Worker/App result.

## Performance and remaining gates

The parent's read-only 157,738-member probe measured the original JSON signature path at 748.829–774.528 ms. Its binary probe using the same 500-ID batches and reversed ranked IDs measured 422.445–454.819 ms (`.cache/search-tree-identity-binary-batched-probe.log`). These are parent-supplied component timings, not this owner's final packaged-worker latency measurements. Production now uses the versioned binary format with explicit type/error checks.

The concurrency test proves that an intentionally blocked actual tree save no longer occupies the ordinary query lane or session lock. It does not establish p95 first-screen latency: signature capture still runs during search, and disk/CPU contention still exists. Final real-package repeated keyword/browse measurements with actual autosave, the 160k-scale signature profile, UI lifecycle testing, native/DAW/device verification, candidate packaging, and complete backend/full-project regression remain parent-owned follow-up gates. No claim is made that no-save timings represent UI smoothness.

## September 9 catalog-lock regression

The parent's final combination ended with 1 failed / 65 passed in 272.68 seconds (`.cache/search-tree-backend-parent-final.log`). An ordinary keyword search encountered the application's own transient writer at its first allowed-ID SELECT. The new reader's 250-ms timeout had replaced the old connection's 30-second tolerance. Merely issuing `BEGIN` had neither acquired a read lock nor pinned a WAL snapshot before yielding to the search body.

The approved fix keeps a 30-second overall acquisition deadline but uses at most 50-ms SQLite busy waits, with cancellation checkpoints between attempts. Before yielding, `catalog_read` starts a transaction and executes/fetches `SELECT rootpage FROM sqlite_schema LIMIT 1`. Only BUSY/LOCKED while establishing that transaction is retried; a failed attempt is rolled back before retry. A successfully established transaction is yielded exactly once. The caller's filters, membership, identity validation, and hydration therefore share the same read transaction; the search/query body is never replayed. Corruption and other non-busy errors are not retried. URI `mode=ro` and `query_only=ON` remain in force.

`tests/test_search_performance.py` had monkeypatched the old `desktop_service.connect` entry point, so its actual SQL assertions no longer observed the search connector. With explicit parent permission, only the `search_sql` fixture hook was changed to wrap `desktop_service.catalog_read`; no test assertion or search-contract expectation was relaxed.

New owner tests: `tests/test_search_catalog_locking.py`. They use a real exclusive writer held by a dedicated test thread, cover ordinary search and durable restore after release, cancellation during contention without snapshot publication, an explicit shortened acquisition deadline, WAL snapshot consistency before yield, no retry of the yielded body, and fail-fast corruption handling. Test databases and logs remain under E-drive `.cache`; no user process is controlled.

Evidence so far:

- `.cache/catalog-observer-red.log`: real performance-observer RED, 1 failed / 12 deselected in 35.18 seconds (`StopIteration`, original SQL assertion unchanged).
- `.cache/catalog-lock-red.log`: initial locking suite, 4 failed / 4 passed in 89.03 seconds.
- `.cache/catalog-lock-probe-red.log`: deterministic acquisition/WAL-snapshot RED, 2 failed / 6 deselected in 1.19 seconds.
- `.cache/catalog-lock-probe-green.log`: acquisition deadline, WAL snapshot pinning, non-replayed body, and corruption GREEN, 4 passed / 4 deselected in 1.64 seconds.
- `.cache/catalog-regression-green.log`: the specific parent failure, all 8 new locking cases, and the full performance file completed with **27 passed in 411.35 seconds**, exit code 0. The owned session 20319 has completed and been consumed; no new test run was started after the parent's final combination began.

Completed targeted command (after sourcing `scripts/dev-env.ps1`, with `PYTHONIOENCODING=utf-8`):

```text
.venv/Scripts/python.exe -u -B -m pytest tests/test_search_tree_integration_review.py::test_descendant_requery_with_deleted_persistent_parent_fails_closed tests/test_search_catalog_locking.py tests/test_search_performance.py -x -q --tb=short --durations=10 -o cache_dir=.cache/pytest-catalog-regression --basetemp=.cache/catalog-regression-green-temp
```

Production is re-frozen. At 2026-09-09 00:27:24 +08:00, all five owned production hashes matched the parent's `.cache/search-tree-readlock-parent-before.json`. Current hashes and the two relevant test-file hashes are recorded in `.cache/search-tree-catalog-fix-hashes.log`.

| Production file under `src/sfx_model_kit` | Current SHA256 |
|---|---|
| `search_tree.py` | `3C05307529E7B94504E095564181461D357CF32773B36AD58CD2C6224D9790C2` |
| `search_sessions.py` | `CA8DA602E727420B580DADF889710DCF9E93262D622BAE6EFB3C4CEB854734CA` |
| `desktop_service.py` | `3A8D93ED38F0B8CDD50B68D2CAF489E0A5C8D5ABE5F5ED1D6E8BCFE0B9BBE15F` |
| `request_scheduler.py` | `61DC022BC6FC1048874EE83A346F655313321521C54EA1C9C5F4220601A7766E` |
| `request_context.py` | `05891E3455DF481D48EDCA7536EECA97BD77E1F1BCC46544797002D205B22502` |

The parent owns the new final combined run and `.cache/search-tree-readlock-parent-final.log`; this handoff neither controls its session nor claims its pending outcome as GREEN. The earlier 42-test lightweight freeze proof and Python Worker protocol evidence remain separately identified above. Full combination and fresh packaged-runtime validation remain parent-owned gates. No further production change will be made without first reporting a necessary fault to the parent.

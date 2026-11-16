# Independent persistent-search-tree backend review — 2026-09-08

## Status and scope
- **Read-lock fix frozen-D independent recheck passed on 2026-09-09 (Asia/Shanghai): 35/35 in 61.55 s, exit 0.** Scope is exactly the original 21 independent, existing 6 concurrency, and new 8 catalog-locking cases. No remaining must-fix finding in this bounded review; parent still owns full regression and fresh-package acceptance. Frozen-C GREEN and subsequent parent RED receipts remain historical evidence below.
- Owned only new `tests/test_search_tree_independent_review.py` (21 collected cases) and this report; no production or existing-test edits, Git, broad suite, installs, network, GUI, D-drive or source-audio access.
- Synthetic SQLite/NumPy fixtures only, including two existing synthetic service fixtures; temp/cache/logs remain under project `.cache` on E:.
- Approved contract: `docs/superpowers/plans/2026-09-08-persistent-search-tree.md`, including maintenance lane and atomic commit action. Only the three explicitly requested test files were run for frozen D; no broad suite. No tests or production files were added/changed during frozen rechecks. Historical memory informed snapshot scope only, not current pass claims.

## Concrete findings and latest status
1. **P2 — resolved on frozen revision C: failed SQL commit left RequestContext committed.** `test_failed_sql_commit_does_not_claim_committed_to_cancel` originally denied SQLite COMMIT, verified rollback, then observed `context.cancel() == 'committed'`. This was an internal state inconsistency, not proof of an exposed save-RPC durability acknowledgment. Frozen `search_tree.py:224` uses `commit_action(connection.commit)`; `request_context.py:42` holds the cancellation lock across the action and marks committed only after success. Original independent assertion and success/failure cross-thread cancellation cases now pass.
2. **P2 — resolved on frozen revision C: receipt retry acknowledged corrupted snapshot.** `test_lost_ack_retry_does_not_acknowledge_corrupted_payload` replaces stored rows with same-length zero bytes, expires live sessions and retries after restart. The old receipt fast-path returned success. Frozen `search_tree.py:360` consumes `_verified_chunks` before acknowledgment; the unchanged corruption rejection and intact receipt retry cases now pass.
3. **Fixed in sampled owner revision: missing singleton state row.** `DELETE FROM state` originally raised raw `TypeError: 'NoneType' object is not subscriptable` in `_budget`, bypassing the controlled storage error. Latest focused rerun passes.
4. **Fixed in sampled owner revision: SQLite dynamic checksum type.** TEXT `chunks.checksum` originally raised raw `TypeError: a bytes-like object is required, not 'str'` in `hmac.compare_digest`. Latest focused rerun passes. TEXT row/signature blobs already failed closed correctly.
- All four initial failures were sent immediately to parent and are now GREEN on frozen C; no production fixes attempted by this reviewer. Parent approved maintenance-lane plan changes before this final recheck.

## Executed evidence
All commands used `. scripts/dev-env.ps1`, `$env:PYTHONDONTWRITEBYTECODE='1'`, and `.venv\Scripts\python.exe -B -m pytest`, with unique project `.cache` basetemps and `--tb=short`. Historical rows below target `tests/test_search_tree_independent_review.py`.

| Run / additional arguments | Actual result | Raw log under `.cache/` |
|---|---|---|
| Initial `-x -q` | **1 failed**, 10.12 s; real product RED, fixture/collection succeeded | `search-tree-independent-first-red.log` |
| `-q -k 'not failed_sql_commit'` | **3 failed, 14 passed, 1 deselected**, 20.60 s | `search-tree-independent-rest.log` |
| `-x -q -k 'cancellation_after_chunk or corrupt_sidecar_before or response_mutation'` | **3 passed, 18 deselected**, 15.68 s | `search-tree-independent-extras.log` |
| `-q -k 'failed_sql_commit or missing_state_row or sqlite_dynamic_blob_types or lost_ack_retry'` | **2 failed, 4 passed, 15 deselected**, 6.33 s | `search-tree-independent-core-recheck.log` |
| Frozen C: `tests/test_search_tree_independent_review.py -x -q --basetemp=.cache/independent-tree-review-frozen-21` | **21 passed**, 56.08 s, exit 0 | `search-tree-independent-frozen-21.log` |
| Frozen C: `tests/test_search_tree_concurrency.py -x -q --basetemp=.cache/independent-tree-review-frozen-concurrency` | **6 passed**, 1.52 s, exit 0 | `search-tree-independent-frozen-concurrency.log` |
| Frozen D: `tests/test_search_tree_independent_review.py tests/test_search_tree_concurrency.py tests/test_search_catalog_locking.py -x -q --basetemp=.cache/independent-tree-readlock-final-35` | **35 passed**, 61.55 s, exit 0 | `search-tree-independent-readlock-final-35.log` |

Historical A/B/C results are revision-specific. The final combined run covers all 35 requested cases on frozen D, including the unchanged independent assertions that previously exposed four REDs. Initial and parent RED logs remain preserved. Timings are execution samples under concurrent parent regression, not performance acceptance claims.

## Passed checks and limits of evidence
- Accepted member identities cannot be reassigned at save through library, size, or modified-time changes; earlier parent/owner tests cover paths. Restored parent cannot be substituted even by a second durable alias of the exact same original snapshot binding.
- Returned options/diagnostics and caller filters/results cannot mutate saved options, frozen diagnostics, or ordered rows; private bindings/signatures are absent from tested response boundaries.
- Valid lost-ack receipt survives restart/live-session expiry and preserves title, offset, selected member and active node; unknown expired tokens reject.
- Real 32-node limit includes empty snapshots without eviction. Aggregate row overflow rejects using deliberately inflated SQLite row counts; logical byte failure includes rows, signatures, JSON and receipts and rolls back without usage growth. Defaults are 32 / 2,000,000 / 128 MiB.
- Oversized chunk rejects before NumPy buffer decoding. A 4,099-row, two-chunk snapshot preserves byte-exact rows and last-member selection/offset, rejecting out-of-range view updates atomically.
- Cancellation observed during chunk insertion rolls back node and receipt, preserves prior node, and permits retry from the same accepted snapshot.
- Corrupt sidecar present before a new `DesktopService` constructor does not prevent ordinary search; tree listing fails without replacing the corrupt bytes.
- Not exercised: literal 2-million-row or 128-MiB stress/RSS ceiling, every corruption/interleaving permutation, multi-process filesystem fault/power loss, real Worker restart protocol, full suites, packaged runtime, or GUI/audio acceptance. Four-thousand-row view evidence is not million-row performance evidence.

## Frozen concurrency and lock-order review
- `request_scheduler.py:20` keeps search on query and tree CRUD/list on maintenance. Dispatch runs outside the scheduler condition (`:236`); cancellation may take condition then context, while SQL commit under context never reacquires scheduler condition. No reverse edge found in reviewed paths.
- `search_tree.py:190` owns store lock through its transaction. Save takes store then briefly session-registry lock through `get`, retaining a strong snapshot reference before disk work. Sessions never take the store lock: `search_sessions.py:55` and `:66` allocate/copy outside registry locking, `:79` copies metadata before locking, and get/prune/publish hold a narrow reentrant lock. No store/session inversion found; eviction removes registry membership without invalidating already-retained rows/signatures. Eviction before capture still rejects.
- Restore/refine obtains its immutable snapshot while holding the store lock, then releases it before catalog validation/query publication (`desktop_service.py:181`, `:199`). An overlapping deletion can follow that completed load; retained in-flight scope does not widen, and a subsequent child save still checks that durable parent exists/matches. This is load-time ordering, not cancellation of every in-flight reader upon deletion.
- All 6 existing concurrency cases passed: lane mapping; commit success/failure versus blocked concurrent cancellation; pre-cancel/contextless action; query publication while autosave commit is blocked; session-lock access while array allocation is blocked. The scheduler test uses synthetic dispatch, not an end-to-end real keyword latency benchmark. Atomic action is verified for normal cross-thread cancellation, not arbitrary reentrant callbacks inserted inside SQLite COMMIT.

## Tested SHA-256 source revisions
Initial review (`first-red`, `rest`) read tree revision A; extras/core recheck read B. Frozen C before/after hashes match both `.cache/search-tree-backend-freeze-hashes.log` and `.cache/search-tree-backend-parent-before.json` for all five scoped production files. Independent captures: `.cache/search-tree-independent-freeze-before.json` and `-after.json`.

| File under `src/sfx_model_kit/` | SHA-256 |
|---|---|
| `search_tree.py` — A | `4A030C56F0BBBC8709AB5E480F049A4B8D8F84D25E1EEF5EDDA518F612761656` |
| `search_tree.py` — B | `4C209ADE3EE551503F277171F084933906A75C56EAEE3E391C3643B8F9767BBC` |
| `search_tree.py` — frozen C | `844458A21644B3075744AB393D3A4FCE1DA6C6A3366EA0ECD3FEA6D9B9AB7DD2` |
| `search_tree.py` — read-lock frozen D | `3C05307529E7B94504E095564181461D357CF32773B36AD58CD2C6224D9790C2` |
| `search_sessions.py` — A/B | `1379F04F8ABF84E0E5B00892895642186DC4976B5B5492662C17687E6E22F36E` |
| `search_sessions.py` — frozen C/D | `CA8DA602E727420B580DADF889710DCF9E93262D622BAE6EFB3C4CEB854734CA` |
| `desktop_service.py` | `3A8D93ED38F0B8CDD50B68D2CAF489E0A5C8D5ABE5F5ED1D6E8BCFE0B9BBE15F` |
| `request_context.py` — A/B | `E1F6931E177295C5988CE5CA845A144697C104B34DA38F15D059700DF441EFB3` |
| `request_context.py` — frozen C/D | `05891E3455DF481D48EDCA7536EECA97BD77E1F1BCC46544797002D205B22502` |
| `request_scheduler.py` — A/B | `26C5D338DAD510F7E2F77148E181A9439AAD11812A3B119E7385122198DD0734` |
| `request_scheduler.py` — frozen C/D | `61DC022BC6FC1048874EE83A346F655313321521C54EA1C9C5F4220601A7766E` |

Test-file SHA-256 at recheck completion: independent `9F8D817E6C5ECA17907D722C49B700281935D5CEECD5AC42320E4BB0BD4DE84F`; existing concurrency `C229EF9A7E6D3F775C38B57C3BDAA7C5AF055962499B793C9363DFBFF1139D09`.

Frozen-D evidence: all five production hashes matched before/after and both `.cache/search-tree-readlock-parent-before.json` and `.cache/search-tree-catalog-fix-hashes.log`. Independent captures are `.cache/search-tree-independent-readlock-before.json` and `-after.json`. All three test hashes matched before/after (`.cache/search-tree-independent-readlock-tests-before.json` and `-after.json`); catalog-locking SHA-256 is `CDF51528B2167479978ADD4C6F0D357A4C36CB2898829E1F677B96D2F1C37803`.

## Handoff gate
Parent `.cache/search-tree-backend-parent-final.log` records **1 failed, 65 passed in 272.68 s**. `test_descendant_requery_with_deleted_persistent_parent_fails_closed` fails at its initial ordinary `service.search("metal", mode="keyword")`, before its deletion/refinement assertion: `desktop_service.py:229` executes the first allowed-members SELECT and receives `sqlite3.OperationalError: database is locked`, wrapped by `catalog_read` as `SearchTreeError`. The traceback confirms the read-lock failure; attribution to the short internal history-writer lock and the 0.25-second timeout regression is the parent's diagnosis.

Frozen D addresses this boundary in `search_tree.py:85`: the connection stays read-only/query-only; BEGIN is followed by an actual `sqlite_schema` read before yield to pin the snapshot. Only SQLITE_BUSY/SQLITE_LOCKED during pre-yield establishment are retried after rollback. Busy waits are at most 50 ms per slice, with cancellation checkpoints and a 30-second total monotonic deadline, plus at most 5 ms between attempts. This is not one uncancellable 30-second SQLite wait. Errors from the yielded query body are outside the retry loop and are not replayed.

All 8 requested lock tests passed: ordinary search and durable restore survive a writer held longer than the former 0.25-second timeout; both can cancel without publishing sessions; persistent contention reaches an explicit shortened test deadline; WAL snapshot identity is pinned before yield; post-yield busy does not re-enter the query body; corrupt databases are not retried as lock contention. The deadline test lowers the total budget to 0.15 seconds; it is not a literal 30-second contention-duration measurement. Cross-thread commit and narrow-session-lock cases also remain GREEN in the same 35-case run.

Frozen-C receipts remain unchanged and frozen-D independent review is complete. This is backend SQLite-lock evidence, not a GUI diagnosis. Parent's broader 30-file regression and fresh Worker/package build remain separate gates; no frontend rerun, GUI operation or package build was performed here. Any subsequent scoped-source change requires renewed verification before reusing this frozen-D receipt.

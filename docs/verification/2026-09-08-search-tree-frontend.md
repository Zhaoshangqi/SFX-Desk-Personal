# Persistent search tree frontend increment — 2026-09-08

## Scope and ownership

Implemented the frontend increment against the frozen persistent-search-tree RPC contract. This is an independently implemented reliability enhancement; full durable-tree parity with the original product has not been established. This increment does not complete R0–R9 or the 57 parity items. Cross-layer acceptance, packaged Worker restart verification, native tests and candidate packaging remain owned by the parent task.

Changed only `desktop/src/App.tsx`, `desktop/src/search-model.ts`, `desktop/src/contracts.ts`, scoped rules in `desktop/src/styles/workbench.css`, new `SearchTree.tsx` and `search-tree-controller.ts`, new owned `App.search-tree.test.tsx`, `search-tree-controller.test.ts` and `search-tree-pagination.test.tsx`, and this document. No Python, Rust, dependency manifest, source audio, original installation/index, Git branch or commit changes. No browser, GUI, native application, clipboard or OLE control, installation or network access for implementation/verification. Test audio paths are synthetic fixtures, not source-audio operations.

Curie's `desktop/src/search-tree-review.test.tsx` is read-only to this increment. Its frozen 33-case SHA-256 is `9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4`. The parent's `tests/test_search_tree_integration_review.py` and `scripts/verify_packaged_search_tree.py` were not modified or run by this increment.

## Implemented behavior

- Saved descriptors create hierarchy, not inferred live sessions. Loading validates descriptor fields, search mode/sort, filter shape, presentation numbers, advertised bounds, unique IDs, parent existence, cycles and active ID. Null/unversioned legacy responses retain temporary nodes; rejected RPCs remain visible with retry and never silently downgrade to temporary mode.
- Explicit exact restore uses only `tree_node_id`, `offset`, `limit` for durable nodes, without depending on an optional descriptor in the search response. Following the pagination correction below, `nodePageRequest` prefers the current live `session_id` for paging, using the saved ID only when no live session exists. Explicit child refresh uses `within_tree_node_id`; temporary scopes keep `within_session`. Parent fields are mutually exclusive; failed child restores never cause a global fallback.
- Accepted non-page foreground and batch results queue saves without awaiting persistence for first-screen rendering. Save payload has exactly `node_id/session_id/parent_id`; acknowledged authoritative options replace the local executed-condition copy. UUIDs prevent restart collisions. Parent save acknowledgment precedes child save. Batch work never activates its result nodes.
- Persistence states distinguish temporary, saving, failed, retryable and saved. Null/malformed/mismatched acknowledgments are not success. View-state retries use update only, not inference or a replacement snapshot. Lost save acknowledgments retain a record that a commit may have happened: deletion contacts the server and, after an uncertain delete, removes local state only when a valid list proves absence.
- Durable mode never slices off ancestors or failed nodes. Backend 32-node / 2,000,000-row / 128-MiB capacity failures remain visible. At most 100 unsaved local nodes are retained in addition to the bounded saved tree. Foreground/batch reservations reject excess work before inference; the user can retry saving or delete branches. Legacy-only temporary mode retains its prior recent-32 behavior.
- Real nested tree UI supports rename, collapse/expand, subtree deletion and selected page/row/scroll restoration. Selection, scrolling, page changes and activation are persisted during usage, not only on unload. Mutations serialize and coalesce newer presentation edits without allowing an older receipt to overwrite them. Storage-load errors use a separately labeled, visible polite status with retry; node write failures remain explicit errors.
- API disposal suppresses late list/save/update/delete publications. Reconnect clears obsolete live result sessions. Restore sequence guards protect newer searches and query/policy edits. Deleted parent scopes reject late foreground responses; deleting a batch parent stops the remaining batch. A late delete receipt cannot cancel an unrelated newer foreground search.
- Initial browsing is independent of a blocked tree list. While loading, its anonymous result is provisional and not automatically saved. A valid saved active node restores only if there is no newer search or user edit; empty/legacy loading adopts the provisional browse. Explicit use of provisional browsing can materialize the parent for refinement. Late browsing cannot replace an already restored node or newer draft/search. Library-status refresh/scan controls do not falsely take search-edit ownership.

## TDD and review evidence

All logs are under `.cache/search-tree-frontend/` on E:. Initial tests were written and executed before production implementation.

| Evidence | Observed result |
|---|---|
| `red.log` | 4 genuine missing-behavior failures, not import/collection failures |
| `red-races.log` | Failed-load recovery and deleted-parent admission regressions reproduced |
| `red-capacity-lifetime.log` | Bounded admission, local descendant deletion, reconnect session and active fallback regressions reproduced |
| `red-draft-view.log` | Query edit ownership, view capture during restore and real RPC-error handling regressions reproduced |
| `red-independent-review.log` | Curie's original 29 cases: 23 passed / 6 failed; lost-save-ack deletion plus five validation failures |
| `green-independent-review.log` | While Curie completed the frozen review file, its additional inactive-ancestor/held-child-response case also reproduced RED |
| `green-review-draft-view.log` | Frozen 33-case review plus then-current owned tree tests: 65 passed |
| `red-batch-scope.log`, `red-delete-newer.log` | Deleted batch-parent continuation and late deletion cancelling newer search reproduced |
| `first-full-npm-test.log` | First full run: 608 passed / 12 failed; retained rather than overwritten |
| `green-full-regressions.log` | Status/reference compatibility and tree regressions: 159 passed; no old assertions or independent review tests changed |
| `red-independent-startup.log` | Two genuine slow-list/first-screen failures before decoupling startup |
| `green-independent-startup.log` | Startup, tree, status and reference suites: 178 passed |

The first full run included a reference-preparation wait failure under default parallelism. Reference implementation/tests were not changed; the bounded-worker regression run passed. Final runs limit Vitest to four workers without changing test assertions or dependency configuration.

## Pre-pagination verification baseline

Candidate frontend was frozen and verified through **2026-09-08 23:50:57 +08:00**, with no production source changes during that verification interval. This is now the **pre-pagination baseline**, not the final freeze after the authorized paging correction. Manifest 96 is likewise not final package evidence for the correction.

| Final evidence | Result |
|---|---|
| `owned-tests.log` | 6 suites / 131 tests passed, exit 0, 17.69 s |
| `full-npm-test.log` | All 33 suites / 622 tests passed, exit 0, 29.83 s |
| `npm-build.log` | TypeScript check and Vite production build passed, exit 0; 50 modules transformed |
| `source-hashes-before.json`, `source-hashes-after.json` | Every file under `desktop/src` hashed before owned/full/build and afterward; 0 source changes |
| `freeze-time.txt`, `verification-receipt.json` | Freeze start and final receipt; `ownedExit=0`, `testExit=0`, `buildExit=0`, `sourceChanges=0` |

Baseline SHA-256: `App.tsx` = `908F8F9CBC5C71428275B141A782A9B8DCFAABAF7FF9A6ACDBB52364A52556B2`; `search-tree-controller.ts` = `FD4C46B3A5E6B0C8022463244E3E746A18AA286C220BDADD7EE3FDB6A6C685DC`. Curie's review-file hash remains the frozen value recorded above. The full suite emits six jsdom `HTMLMediaElement.pause()` not-implemented diagnostics; they are not native playback checks and did not fail tests.

## Pagination correction — 2026-09-09

The parent identified that sending `tree_node_id` for every page needlessly reloaded and validated the entire durable membership. A separate `nodePageRequest` now uses `session_id` whenever the node has a live token obtained in the current API lifetime. Restart/no-session paging still uses `tree_node_id`. `nodeSnapshotRequest` is unchanged: explicitly restoring the node always uses the saved ID and therefore still requests complete off-page identity validation.

Page failures preserve the current page and scope. For a durable node, the UI exposes an explicit “恢复原搜索范围” action that restores only that saved node. No errors, expired sessions or cancellation trigger automatic restoration, inference or a global query. Search generations and API reset clear stale recovery actions. No backend, controller, dependency, timeout, original review or reference-playback test changes were needed. One owned view/paging test expectation now explicitly requires the corrected session request rather than the old slow path.

Evidence is isolated under `.cache/search-tree-frontend/pagination/`; all pre-pagination logs and hash receipts remain intact. `red-fixture.log` records the initial incomplete pagination fixture and is **not** accepted as product RED. After correcting the fixture, `red.log` records 6 genuine request-contract failures / 22 passes; `green.log` records 100/100 passing targeted tests, including Curie's unchanged 33 cases. The new `search-tree-pagination.test.tsx` covers session paging, no-session saved paging, explicit full restore/off-page failure, expiry, arbitrary page errors, cancellation and stale recovery ownership.

The pagination subdirectory's `first-*` records preserve the first final run: 138 owned tests and 629 full tests passed, but TypeScript rejected a possibly-undefined test-mock call parameter in the new fixture. Its search-call projection was corrected with a non-null type assertion; no production behavior or old test assertions changed for that correction. Final owned/full/build verification was rerun afterward.

**Final post-pagination freeze:** 2026-09-09 **00:02:59 +08:00**; verification completed **00:03:49 +08:00**. No production changes remain pending.

| Final pagination evidence | Result |
|---|---|
| `pagination/owned-tests.log` | 7 suites / 138 tests passed, exit 0, 15.79 s |
| `pagination/full-npm-test.log` | All 34 suites / 629 tests passed, exit 0, 30.75 s; four workers, unchanged timeouts |
| `pagination/npm-build.log` | TypeScript check and Vite production build passed, exit 0 |
| `pagination/source-hashes-before.json`, `pagination/source-hashes-after.json` | Every `desktop/src` file unchanged throughout final owned/full/build verification |
| `pagination/freeze-time.txt`, `pagination/verification-receipt.json` | New freeze timestamps; `ownedExit=0`, `testExit=0`, `buildExit=0`, `sourceChanges=0` |

Final production SHA-256: `App.tsx` = `99348A8BC882D9EC5918EC46F72C98B8F016C63D9F7071E1C3FF4CCB4E3D3B28`; `search-model.ts` = `443BDF707892FE68D2FB820A39B74CCDDE701E97323544067E9FDB9150A0CA93`. The controller SHA remains `FD4C46B3A5E6B0C8022463244E3E746A18AA286C220BDADD7EE3FDB6A6C685DC`, and Curie's 33-case review SHA remains `9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4`. The suite still reports six jsdom pause diagnostics, without test failure.

Frontend RPC-contract tests do not constitute a measured latency claim or fresh packaged-candidate acceptance. Manifest 96 and all pre-pagination receipts remain baseline evidence only; a new packaged candidate and cross-layer acceptance remain the parent task's responsibility.

Commands use `. .\scripts\dev-env.ps1`, existing E-drive `desktop/node_modules`, E-drive temporary/cache directories, and `npm.cmd`; no dependencies were installed. Full frontend testing is `npm.cmd test -- --run --maxWorkers=4`; build is `npm.cmd run build` (`tsc --noEmit && vite build`). DOM tests do not establish actual visual layout, native playback/device behavior, real OS drag/drop, DAW reception, backend catalog identity validation, packaged restart behavior, inference latency or retrieval quality. Those gates remain unpassed by this frontend-only increment.

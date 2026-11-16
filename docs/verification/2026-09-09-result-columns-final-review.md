# Result columns — independent final spec/code review

**Final verdict: changes requested — one confirmed P1 (RC-F1) and one confirmed P2 (RC-F2) remain. RC-F3 was corrected by the parent and independently rechecked before finalization.** Passing isolated tests do not establish production cross-column request independence. This report does not declare the increment, package, R2/R5, or full goal complete. Package preparation can continue independently, but these findings are not acceptance passes.

## Scope and evidence boundary

- Reviewed `docs/superpowers/plans/2026-09-09-result-columns.md` against this task's `2026-09-09-result-columns-original-audit.md`, then inspected the actual App/store/pane/tree/layout integration. Workspace is notGit.
- Followed the real request adapter into the existing native reservation and Python scheduler **read-only**, because frontend mock ownership alone cannot establish production cancellation behavior. No original installation/index/audio/auth/license access, original JS execution, GUI/browser/desktop/DAW operation, installation, build, native test compilation, or package launch occurred.
- Sole authored artifact: this report. No production source or test files changed by this reviewer. Installed npm tests used process-local `TEMP`/`TMP` under the existing E: `.cache/temp`, npm cache under E: `.cache/npm`, and ordinary test caches on E:. In-memory Node checks created no fixture or temporary files.
- Parent/other reviewers edited App, SearchTree, and MetadataEditor during the earlier inspection. The final nine-file npm run below had unchanged before/after fingerprints for the nine explicitly tracked source/test files. Principal findings were rechecked against the source at **2026-09-08T19:21:28.2794601Z / 2026-09-09 03:21:28 +08:00**, before this receipt.

## Confirmed remaining findings

### RC-F1 — [P1] Production scheduling still cancels other columns' work

**Locations:** `desktop/src/App.tsx:50`, `desktop/src/App.tsx:351`, `desktop/src/App.tsx:421`, `desktop/src/App.tsx:510`; `desktop/src/lib/backend.ts:51`; `desktop/src/lib/request-scheduling.ts:20`; `desktop/src-tauri/src/worker/scheduling.rs:82`; `src/sfx_model_kit/request_scheduler.py:127` and `src/sfx_model_kit/request_scheduler.py:150`.

Every column's ordinary search, snapshot restore, paging and home request still uses the same scheduling scope `"search"`; every column's batch uses `"batch"`. `scheduleRequest` reserves only `{scope}` and submits `{scope,generation}`. Neither the frontend protocol nor native reservation carries a column/lifetime owner. Native reservations index generations by the four global scopes.

The actual Python scheduler admits a newer generation by calling `_cancel_through(scope, generation - 1)` at line 139. That function cancels **every** matching earlier context, removes cancelled queued entries, and emits cancellation responses. Running requests are cancelled subject to their existing cooperative/commit boundary. Thus the frontend's separate `searchSequence` refs and closure handles do not make native work independent. Cancelling a later token also advances a scope-wide cancellation watermark, rather than expressing exact per-column ownership.

**Reproduction:**

1. Keep two live result columns A and B. Start a slow or queued search/page/restore in A; ensure it has not committed.
2. Focus B without closing/replacing A, then start a different real search or uncached snapshot restore in B.
3. B is admitted with a newer `search` generation. The scheduler cancels A's request. A's App handler suppresses `request_cancelled`, ends its loading state and never installs its requested result. Two concurrent column batches collide similarly through the global `batch` scope.

Expected by the scoped plan: B's request must not cancel A's lifetime. Focus alone does not submit work and is not the failing step; **submitting in B** is the trigger.

**Evidence level:** confirmed directly through the production call chain and cancellation implementation, not a GUI experiment. The App review harness manufactures independently resolvable promises and a cancel spy; it does not implement admission's `_cancel_through`. Passing those tests cannot refute this path. The frontend scheduling tests likewise mock native invocation, not the Python admission policy.

**Correction boundary:** distinguish column/lifetime ownership from global priority lanes through the actual scheduling contract, and test independent owners plus same-owner replacement/cancel against real scheduling semantics. Do not merely remove cancellation, generate arbitrary unsupported scope strings, or claim per-column refs fix the existing native scope behavior.

### RC-F2 — [P2] Main rehome drops the retained lane's bottom-player owner

**Locations:** `desktop/src/App.tsx:100`, `desktop/src/App.tsx:324`, `desktop/src/App.tsx:900`, `desktop/src/App.tsx:1070`, `desktop/src/App.tsx:1134`; `desktop/src/result-columns.ts:125` and `desktop/src/result-columns.ts:176`.

The new `playerSelection` correctly owns a file by API plus `{id,epoch}`. However, both closing main with a donor and disabling multicolumn while retaining a non-main lane create a replacement main with a **new epoch/runtime**. They preserve the donor's view/selection but retire its handle. No App rehome callback remaps `playerSelection.owner` to the retained main. Consequently `columns.get(playerSelection.owner)` becomes undefined, `playerFile` becomes null, the player subtree is removed, and an outstanding preview is cancelled by effect cleanup.

**Reproduction:**

1. Open a secondary lane B, select a file there, and allow its preview to remain pending or ready. Keep main unpinned.
2. Close **main**, leaving B's content rehomed into main; alternatively turn multicolumn off while B is focused.
3. The retained main still has B's results, selected file and node, but the bottom player reads “未选择音效”. This is not closing the selected content: the same content was explicitly retained.

An in-memory check imported the current `result-columns.ts`, performed both operations, and evaluated the exact App owner predicate. Both produced:

```text
retainedMain=main; selectedId=7; nodeId=saved-node
originalPlayerOwnerLive=false; renderedPlayerFile=null
```

Expected: retained donor playback/preview ownership follows the transfer into main; only actually discarded content loses ownership. The original audit specifically records transfer of the donor's playing-column ID. Keep new request epochs dead for safety; remapping the retained player must not revive old search callbacks. Browser/device playback continuity remains a separate manual check even after the state ownership fix.

### RC-F3 — RESOLVED after parent correction: obsolete running batch control

This was a confirmed P2 at the initial review snapshot; the historical reproduction below explains the correction and is **not a remaining finding**. The parent now replaces the control at `desktop/src/app-result-columns.ts:65` with `{running:false, stopped:true}` after stopping the old object, and normalizes pending/running batch items for every lane at `desktop/src/App.tsx:573`. Old identity checks therefore fail while retained query/within-results drafts survive. Independently reran the new background-API-reset regression: **1 passed / 10 filtered-out tests**, exit 0, 2026-09-09 03:25:03 +08:00, 2.19 s. The already verified RC-F1/RC-F2 source branches remain unchanged.

**Locations:** `desktop/src/app-result-columns.ts:56`; `desktop/src/App.tsx:200`, `desktop/src/App.tsx:487`, `desktop/src/App.tsx:503`, `desktop/src/App.tsx:517`, `desktop/src/App.tsx:569`; `desktop/src/search-model.ts:137`.

API cleanup marks each runtime's current batch control `stopped=true` but neither replaces that control nor clears its `running` flag. Column handles/runtimes intentionally survive API replacement. The reset maps every view to `batchRunning:false` but leaves nonfocused columns' batch items unchanged; only the focused setup setter normalizes pending/running items. `startBatch` checks the retained **control.running**, not merely the visible `batchRunning` flag.

Old batch report/finally closures also check only `batchControl.current === control`. That remains true across this API reset, so an obsolete completion still writes statuses into the retained view. The stopped check prevents saving its search result; this finding is **not** an asserted old-result insertion or widened scope.

**Reproduction:**

1. Start a two-item batch in B and leave the first old-API operation unresolved. Focus A.
2. Replace the API/catalog while retaining column handles. Return to B.
3. B has `batchRunning:false`, so its batch action is enabled, but `startBatch` silently returns because the old control still says `running:true`. Pending/running item labels also remain until the old operation settles. If it never settles, that owner cannot start a new batch.
4. Resolve the old operation. Its identity check still passes and it changes the old item rows to cancelled after the API boundary.

A second no-file Node check imported the current `createAppColumns`, `cancelColumnRequests`, `columnField`, and `executeBatch`, with a deferred in-memory promise. It reproduced:

```text
after reset: ownerStillLive=true; batchRunningUi=false
newBatchBlockedByControl=true; statuses=[running,pending]
after obsolete completion: sameControl=true; statuses=[cancelled,cancelled]
```

Expected: API reset retires batch-control identity for **every** retained lane, clears execution flags and normalizes pending items immediately, while preserving intentionally retained query/within-results drafts. Old report/finally callbacks must not modify the replacement lifetime. A fresh batch must not depend on an obsolete API promise settling.

## Previously reported fixes and explicit contract changes

- **Empty failed similarity scope:** fresh similarity/reference views explicitly clear inherited `searchInfo`, `lastSearch`, node, rows and selection before submitting. Parent scope is captured explicitly; failure cannot leave the origin lane's session masquerading as the empty new lane. The prior regression passes.
- **Background durable page cursor:** paging publishes durable offset/selection only for the focused column; background rows/page remain column-owned. The duplicate-node background regression passes.
- **Implicit focus persistence:** an effect keyed by `focusedColumn.epoch` persists active cursor/page/selection/scroll after close/collapse/rehome selects a new focused owner. This fixes the previously missing durable active cursor, but does not fix RC-F2's separate player owner.
- **One bottom player, not focused-row following:** plain focus changes no longer assign `playerSelection` or restart its pending preview. API identity and the owner epoch invalidate an actually obsolete selection. The pending-preview-on-focus regression passes. Same-file playback resumption, device continuity and physical transport are not established by jsdom.
- **Audio/text routing:** cached audio activation uses kind+seed lanes; ordinary text submission from an audio/similar lane opens a separate search lane when enabled and not refining. Seedless explicit forks remain separate, and pinned matching origins are not reused. Similar nodes now correctly label their reference, e.g. `相似:#id`, rather than inheriting a text query such as `door`.
- **Metadata owner/read retry:** the frozen MetadataEditor uses an API/file generation-keyed child, readiness gating, lifetime checks for reads/writes, frozen write targets, independent read errors/retry, and dirty-note revision protection. Its final 19-test subset passes; the App wrong-file regression also passes. No source edits were made here.
- **Strict restore is intentionally different from cached activation:** `SearchTree.tsx:31` exposes **切换搜索** for cached activation. The separate **恢复搜索** action, visible text **校验恢复**, always calls the validation path. `App.tsx:619` accepts `validateSnapshot`; explicit audio restore passes `(node, true, true)`, bypasses the cache and restores in the seeded lane. Ordinary explicit restore directly calls `restoreNode`. This separation is correct and must remain: `nodeSnapshotRequest` uses a durable tree ID or an actual temporary-session request, not a condition rerun.
- **Temporary expiry versus durable recovery:** `nodePageRequest` prefers an existing session. Expiry fails closed with an explicit durable recovery action rather than silently rerunning a query or broadening scope. Cached activation displays already loaded rows; it is not a fresh membership/identity validation. The new explicit validation action preserves that distinction. Ordinary temporary-node activation validates its session; explicit cached forks still copy available page rows.
- **Updated old-test assumptions:** accepting `相似:#id`, scoping row selection to the active external-reference pane, and forbidding preview of an old catalog's file ID after API replacement are justified contract corrections, not permission to weaken cancellation assertions. The final search-tree and review subsets below pass these boundaries.

## Original-contract deviations and still-open parity

These are recorded separately from the three lifetime/cancellation findings, not presented as established original equivalence:

1. **Intentional reliability changes:** durable trees/full identity-validated restores, strict parent subsets, deletion cleanup of every affected cursor, per-lane draft/filter ownership, and fresh epochs on replacement are self-developed safeguards. The original audit did not prove durable full-tree restart behavior and explicitly recorded weaker/different deletion/refinement branches.
2. **Rehome runtime replacement:** the store clones retained view state, creates a new runtime and cancels the donor's operations; the original transferred live view/tab objects and playing ownership. Retiring async epochs is defensible, but the resulting player loss is RC-F2, not an accepted consequence of a safe epoch design.
3. **Playing-lane visibility priority is missing:** original ranking adds 10000 for the playing lane. Current `ResultColumnDescriptor` has no playing owner, and `resultColumnScore` adds only focus, pin and MRU. Current width selection cannot reproduce original playing-lane preference.
4. **Width-growth restoration order differs:** original shrink records reverse-ranked evictions; current `result-column-layout.ts:61` records array-order evictions. In-memory reproduction with array `[A(pinned),B,C(focused)]` and widths `900 -> 300 -> 600` yields visible `[A,B,C] -> [C] -> [B,C]`, leaving pinned A hidden. The audited reverse-ranked stack would restore A first. This remains an explicit layout-parity gap requiring parent disposition, not a visual pass.
5. **Other bounded layout differences:** budget is measured from the result wrapper, rather than the original closest `.content` rectangle; pairs below 600 px and nonfinite inputs are rejected instead of reproducing inverted-clamp behavior. Close/collapse fallback is the store's first uncollapsed array survivor, not preferentially the original currently visible survivor. Native tab-strip context close-others/close-right, playing decoration and table-surface Tab cycling are not implemented by the reviewed layout component. Do not close those original interaction gates based on this increment.
6. **Presentation/persistence boundaries:** runtime lanes/weights are not fully restart-persisted; metadata-field column widths/order are a separate original system, not implemented by the lane splitter. Durable-node rename/validation controls are explicit personal-app additions. Whole R5 table fidelity is not claimed.

## Performance and ownership review

- `App.tsx:84` memoizes layout descriptors by lane identity/name/pin/collapse rather than results/query. The per-epoch callback WeakMap with a current bridge keeps callback identities stable, and ResultPane is memoized. The inactive-pane keystroke regression passes and observes no extra search call. This avoids the previous broad inactive-table redraw, not all rendering work.
- Focused query edits still replace that lane's view and render its current page rows; pages are bounded to 200 rows. SearchTree still renders from its global nodes/cursors, and ResultColumnsLayout's geometry `useLayoutEffect` at line 76 runs after every render, measuring visible panes and writing separator positions. No browser layout cost or large-lane-count p95 was measured; do not infer zero layout work or full performance acceptance from the one render-count test.
- Closing/reusing/replacing lane handles invalidates old store setters and increments the retired runtime's search sequence before cancellation. API cleanup cancels every lane and clears old node/session/result bindings while preserving drafts. Same-seed late-result, deleted-parent late-refine, and API-replacement regressions pass at the frontend boundary. RC-F1 remains the missing production scheduler ownership dimension; the retained-runtime batch dimension RC-F3 is now corrected and specifically rechecked.

## Verification receipt

Installed npm/Vitest only, no build. Final command, working directory `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop`:

```text
npm.cmd run test:run -- src/result-columns.test.ts src/result-column-layout.test.ts src/ResultColumnsLayout.test.tsx src/App.result-columns.test.tsx src/App.result-columns.review.test.tsx src/App.result-columns-performance.test.tsx src/App.search-tree.test.tsx src/MetadataEditor.test.tsx src/lib/request-scheduling.test.ts --no-file-parallelism
```

**Final result: 9 files / 186 tests passed, exit 0; start 2026-09-09 03:19:00 +08:00, duration 38.23 s.** The jsdom diagnostic `Not implemented: HTMLMediaElement's pause() method` occurred; this was not a real media/device test. Test output was filtered to bounded summary/error lines; no build or test source changes.

Before/after equality was verified for App.tsx, SearchTree.tsx, MetadataEditor.tsx, result-columns.ts, ResultColumnsLayout.tsx, result-column-layout.ts, App.result-columns.test.tsx, App.result-columns.review.test.tsx, and MetadataEditor.test.tsx. The final run includes the latest explicit-restore and metadata retry changes. An earlier six-file run passed 136 tests; an interim Metadata run observed 14 passes/5 failures while the other agent was adding retry cases. That interim red state is superseded by the final 186-test run and is **not** a remaining metadata finding. Counts overlap and must not be added together. Parent-reported native/full-suite results are not independently rerun or claimed by this reviewer.

Subsequent RC-F3 correction was checked separately using `npm.cmd run test:run -- src/App.result-columns.test.tsx -t marks --no-file-parallelism`: one selected test passed, ten skipped by the filter. An initial selector invocation exited before producing a Vitest result and is not counted. The 186-test receipt predates this last patch: its App SHA was `847c2cca82018f65a87bbf306f54138a0c60fd6a4896364a40a07fa16a355571`, helper SHA `1f5062c015641f12eabec15e6b8d8e015c8d0acf93e067321537249697264ea5`. The table below records their **updated** reviewed hashes. The parent's 784-test/41-file prior full-suite result and native 172/3 ignored result are parent-reported; its new final full-suite rerun remains outside this independent receipt.

The two lifetime reproductions and the layout-order reproduction ran current local TS modules through Node in memory, with no original code, native invocation, file/audio access, React rendering, or authored test files. Their state outputs are given in the findings. RC-F1 is source-chain proof; no new real Worker request was submitted.

### Reviewed source fingerprints

| File | SHA-256 |
| --- | --- |
| `desktop/src/App.tsx` | `17b6392f4c45f35787e40fe9779bfe5a53b3b28a84c29c0259d9900363d59ea0` |
| `desktop/src/app-result-columns.ts` | `bddb0b76c01db3aee65d8074d1822c4bcab2f14182ec1be9638db8f0ea6510cf` |
| `desktop/src/ResultPane.tsx` | `9f51a74977565ef65078f4536ff598cfa20c578484ccdf72b09cc80c65d13cfd` |
| `desktop/src/SearchTree.tsx` | `c1721943ea5cd5c897f5700ab8787bff90fc8b32b6f3a0cddcbacce4dfb9136f` |
| `desktop/src/result-columns.ts` | `c1aae7a78455be982f10cb5503f514b66b328844981a0bf2b56821f9d3c5e86e` |
| `desktop/src/ResultColumnsLayout.tsx` | `459c6928c55762ad15e6e777b813033b882669989da3e9aa59e3c89dca16cb75` |
| `desktop/src/result-column-layout.ts` | `258f63a641af42491d472d536ec6ce0618f4db4bdd89cb3197f42ccd0232cf90` |
| `desktop/src/MetadataEditor.tsx` | `4e3e3af737622cd990cb074cf72877ead81c1a6762491ab174ae1893f63084b5` |
| `desktop/src/lib/request-scheduling.ts` | `ed7ba64d7ba8ff05ac4e2dcf1144a181b977832e044558bc69a67b36c2ee2970` |
| `desktop/src/lib/backend.ts` | `f3cd2acc6faa86b1270c44c957dec5a1c2f05e6daa7ecd460f823d2dbd21f984` |
| `desktop/src-tauri/src/worker/scheduling.rs` | `9d70a868c926eba4a9e7bb16e322d57b222623c63acecb5436ce4ce7a99ce0df` |
| `src/sfx_model_kit/request_scheduler.py` | `61dc022bc6fc1048874ee83a346f655313321521c54ea1c9c5f4220601a7766e` |

## Remaining gates

- Resolve/review RC-F1 through actual native/Worker ownership semantics, including two independent searches, independent batches, same-owner replacement, queued/running cancellation and commit boundaries. Mock promises alone are insufficient.
- Resolve RC-F2 without weakening dead-epoch/API rejection and add retained-donor player regressions. Preserve the now-passing nonfocused API-reset batch regression and RC-F3 control-retirement correction.
- Explicitly disposition the listed original layout/keyboard differences; keep full R2/R5/57-item obligations visible.
- Parent owns the ongoing full frontend rerun, package provenance/build/isolated-package checks, and any subsequent code changes; this report covers only the fingerprints above.
- Real DPI/narrow-window splitter geometry, keyboard focus/accessibility, native tab drag/reorder, one audible transport, preview/region continuity through rehome, device behavior, OS drag and DAW receipt, original-side visual comparison, and large-library multi-column latency remain unexecuted manual/integration gates. No original rehash was needed or performed in this review.

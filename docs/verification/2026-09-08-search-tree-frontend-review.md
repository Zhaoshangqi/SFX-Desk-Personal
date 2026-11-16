# Independent frontend persistent-search-tree review — 2026-09-08

## Status and ownership

**SIGNED GREEN — final post-pagination frontend revision, bounded independent 33-case review.** After the parent's second explicit frontend freeze, independent execution completed **2026-09-09 00:10:11 +08:00**: the original **33/33 tests passed unchanged**, exit 0, and all **70 `desktop/src` files** matched the post-pagination owner manifest before/after, with **zero changes**. The original reviewer-test SHA is unchanged. No 131/138-case run, full suite, typecheck, build, new tests or assertion changes were performed in this second-freeze verification. This signature does not finalize backend, cross-layer, packaged acceptance or all 57 parity gates.

The initial bounded review started approximately 23:30 China time while owner Sagan was still editing. Its actual RED findings and pre-freeze hashes are preserved below as historical evidence, superseded by this signed frozen-source rerun. The reviewer test file was not edited during this verification turn; only this report was updated.

Only new files owned/written by this reviewer:

- `desktop/src/search-tree-review.test.tsx`
- `docs/verification/2026-09-08-search-tree-frontend-review.md`

Read-only review covered `desktop/src/search-tree-controller.ts`, `desktop/src/SearchTree.tsx`, `desktop/src/contracts.ts`, `desktop/src/search-model.ts`, their App wiring and the approved `docs/superpowers/plans/2026-09-08-persistent-search-tree.md`. No production or owner-test edits, git commands, installs, GUI/browser/native/clipboard operations or D-drive writes. Test commands sourced `scripts/dev-env.ps1`; caches/temp remained under the E-drive project. Tests use Vitest/jsdom, not a browser or desktop launch.

## Final second-freeze signature — post-pagination

Reviewer: **Curie / independent frontend review task**. Signed for the source hashes below at **2026-09-09 00:10:11 +08:00**, not for the superseded pre-pagination revision.

| Fresh independent evidence | Actual result |
|---|---|
| Preflight `2026-09-09T00:10:07.9215446+08:00` | Pagination owner before/after manifests each contain 70 files; 0 differences; live inventory contains the identical 70 files; 0 differences from the owner after-manifest |
| `npm.cmd test -- --run src/search-tree-review.test.tsx` | **1 suite / 33 tests passed**, **exit 0**; start 00:10:08; duration **2.59 s** |
| Postflight `2026-09-09T00:10:11.0882456+08:00` | 70 files before / 70 after; **0 source changes**; **0 differences from owner after-manifest** |
| Immutable reviewer-test gate | SHA256 **`9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4`** before and after; no changed/added assertions or tests |

The command sourced `scripts/dev-env.ps1`, checked the original review SHA and equality of both owner inventories to live files **before starting tests**, captured the actual test exit, then independently rehashed the entire `desktop/src` tree. It exited 0 only after confirming the test passed and all source/hash comparisons remained equal. All source files, including the new owner pagination test, were hash-checked; only the original review suite was executed. The only reviewer-authored change this turn is this report.

### Final reviewed revision hashes

| File | SHA256, independently identical before/after |
|---|---|
| `desktop/src/App.tsx` | `99348A8BC882D9EC5918EC46F72C98B8F016C63D9F7071E1C3FF4CCB4E3D3B28` |
| `desktop/src/search-model.ts` | `443BDF707892FE68D2FB820A39B74CCDDE701E97323544067E9FDB9150A0CA93` |
| `desktop/src/search-tree-controller.ts` | `FD4C46B3A5E6B0C8022463244E3E746A18AA286C220BDADD7EE3FDB6A6C685DC` |
| `desktop/src/SearchTree.tsx` | `E798BDEA380C4AC165EADE50992488815369D3E6AB005596D96C3CBFEFE335C4` |
| `desktop/src/contracts.ts` | `F5E129F70F8091766314CC7944E927B58D9ED2746D7F7FAA416C44421E30EC5F` |
| `desktop/src/styles/workbench.css` | `F44DA74BD0E17AA8E04325A47F2DE19F4BBD70B30D06AC161C196FEE7DA49BFB` |
| `desktop/src/search-tree-review.test.tsx` | `9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4` |
| `desktop/src/search-tree-pagination.test.tsx` (hashed, not independently run this turn) | `F16D86A7B7345F73CFC325CB2C2B848A7D811F87E123E4B0B44A9DA2B46927A9` |

Reference evidence was read, not overwritten or substituted for this execution:

- `.cache/search-tree-frontend/pagination/source-hashes-before.json` and `source-hashes-after.json`: both SHA256 `775240BC0665D21C93CD28573AFAFAAD036229A871A782049444CA0073C3E03C`; both contents matched the independent 70-file inventories.
- `.cache/search-tree-frontend/pagination/verification-receipt.json`: SHA256 `F776BA08A955B53D48167459492FD1FC155279C3FF3EB538D1A9DB4304AC8980`; owner `testExit=0`, `ownedExit=0`, `buildExit=0`, `sourceChanges=0`, finished `2026-09-09T00:03:49.0055342+08:00`.
- `docs/verification/2026-09-08-search-tree-frontend.md`: SHA256 `64C840029C35B5BCFE98B8039F510238196EEEE4EF5BC3A8088BD0F8D2E52BCB` at inspection; records final freeze **00:02:59**, full **629/629**, focused **138/138**, and build success. Those broader results remain **owner evidence**, not additional independent runs by this reviewer.

### Final disposition and remaining gaps

The two original lifecycle regressions and five corrupt-response validation cases all remain GREEN inside the unchanged 33-case suite on the final post-pagination frontend hashes. No unresolved failure remains in that bounded suite. Pagination-specific request-contract tests, actual performance measurements and full-suite/build verification remain owner/parent evidence; the unchanged suite is not an independent latency benchmark or exhaustive certification of every pagination interleaving.

The parent separately reports backend freeze reopened for a short database-lock issue. This reviewer neither changes nor signs off that backend work; **complete cross-layer acceptance remains non-final**. Real Worker restart/storage/catalog identity checks, fresh packaged candidate acceptance, physical audio, GUI layout, native/OS drag-and-drop, DAW reception and relevance are not passed by these jsdom tests. The parent-reported manifest 96 and the first-freeze 69-file/131-case receipts remain **pre-pagination baseline only**. **All 57 parity gates are not complete.**

## Pagination follow-up history

After the baseline run, the parent reported a cross-layer pagination performance issue: durable paging reused `nodeSnapshotRequest` and sent `tree_node_id`, causing full snapshot reload/member validation on each page (approximately 400 ms in the parent's observation). This reviewer did not independently benchmark that measurement. Sagan owns the bounded production/test change: introduce `nodePageRequest` that prefers a returned live `session_id`; keep explicit node restore on `tree_node_id` with full validation; on live expiry offer restoration rather than an unscoped whole-library requery.

No additional reviewer tests or assertions were authorized or added. The instruction to wait for the parent's second explicit owner-freeze notice and rerun only the unchanged 33 review cases has now been fulfilled by the final signature above. The first-freeze 131-case/typecheck evidence remains historical baseline, not certification of the new pagination path. Pagination-specific RED/GREEN belongs to Sagan and the parent.

The parent's separately mentioned **96-entry manifest is also pre-pagination baseline**, not post-change evidence. Its count/scope is parent-reported; the first independently inspected frontend manifests contained **69 `desktop/src` files**, and the second-freeze pagination manifests contain **70**. These are distinct evidence sets and must not be conflated. The second-freeze signature above identifies the updated source revision.

## Independent first-freeze sign-off — pre-pagination baseline

Reviewer: **Curie / independent frontend review task**. Baseline signed at **2026-09-08 23:54:44 +08:00**, based on fresh execution rather than the owner's reported results. This signature predates the pagination follow-up and does not certify that later change.

| Independent execution | Observed result |
|---|---|
| Preflight at `23:54:24.4003902 +08:00` | Owner before/after manifests each contain 69 files; 0 manifest differences; live source inventory contains the same 69 files; 0 differences from owner after-manifest |
| `npm.cmd test -- --run src/search-tree-review.test.tsx` | **33/33 passed**, 1 suite, exit 0; start 23:54:24; 2.63 s |
| Related existing six-suite run, `--maxWorkers=4` | **131/131 passed**, 6 suites, exit 0; start 23:54:28; 15.32 s |
| `npm.cmd run typecheck` | **Passed**, exit 0 |
| Postflight at `23:54:44.0363059 +08:00` | 69 files before / 69 after; **0 source changes**, **0 differences from owner's after-manifest**; original reviewer-test SHA unchanged |

The related run used exactly the existing files `src/App.search-tree.test.tsx`, `src/search-tree-controller.test.ts`, `src/search-tree-review.test.tsx`, `src/SearchWorkflow.test.tsx`, `src/search-model.test.ts`, and `src/App.retrieval.test.tsx`, through `npm.cmd test -- --run --maxWorkers=4`. Its 131 cases **include** the 33 review cases, not 131 additional unique cases. No test, assertion, skip marker, production file or dependency was changed. Both test exits and typecheck exit were captured separately; the verification command exited 0 only after checking them and source stability.

### Disposition of the original seven RED cases

- **F1 durable ghost: resolved for the unchanged reproduction.** Read-only fix inspection confirms `saveAttempts` is tracked before awaiting save acknowledgment. Deletion contacts the backend for an acknowledged node or an attempted save; after an uncertain deletion it requires a valid list proving the subtree absent. The committed-before-rejected-ack test now passes with the server map empty. Frozen source: `search-tree-controller.ts:63`, `search-tree-controller.ts:85`, `search-tree-controller.ts:141`.
- **F2 late child publication: resolved for the unchanged reproduction.** App now verifies the tracked refinement parent still exists and is not deleting before publishing the response. The deleted inactive ancestor's late child result is discarded; the unrelated active node is retained. Frozen source: `App.tsx:374`.
- **Five corrupt-response cases: resolved for their unchanged inputs.** Mode/filter shape, negative selected ID, over-limit node count and malformed advertised limits are rejected by the frozen validator. This is validation hardening, distinct from the two real lifecycle failures; it does not establish that a real backend ever emitted corrupt descriptors.
- **Remaining previously passing controls: still green.** No original review assertion was weakened to achieve these results. No unresolved failure remains in the frozen 33-case review suite.

### Independently checked pre-pagination hashes

Every `desktop/src` file was hashed in memory before and after both test runs and typecheck. The full 69-entry source set was also compared to the owner after-manifest; the following are the principal reviewed files and tests:

| File | SHA256, identical before/after |
|---|---|
| `desktop/src/App.tsx` | `908F8F9CBC5C71428275B141A782A9B8DCFAABAF7FF9A6ACDBB52364A52556B2` |
| `desktop/src/search-tree-controller.ts` | `FD4C46B3A5E6B0C8022463244E3E746A18AA286C220BDADD7EE3FDB6A6C685DC` |
| `desktop/src/SearchTree.tsx` | `E798BDEA380C4AC165EADE50992488815369D3E6AB005596D96C3CBFEFE335C4` |
| `desktop/src/contracts.ts` | `F5E129F70F8091766314CC7944E927B58D9ED2746D7F7FAA416C44421E30EC5F` |
| `desktop/src/search-model.ts` | `616E4D878A1BBF586FD4D06E6C00B724250818F0E3E5174AB473A1302C7D6815` |
| `desktop/src/styles/workbench.css` | `F44DA74BD0E17AA8E04325A47F2DE19F4BBD70B30D06AC161C196FEE7DA49BFB` |
| `desktop/src/search-tree-review.test.tsx` | `9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4` |
| `desktop/src/App.search-tree.test.tsx` | `8090E8C7426C00C180F55D25DF16996D390B8F7846686D0B1E43AB571F6DE755` |
| `desktop/src/search-tree-controller.test.ts` | `E7187BAA17B6075D9C73C2BEE94FED125731C9F03A6FE7173B5071AAFF90FA6B` |

Reference receipts were read, not trusted as a substitute for execution or overwritten:

- `.cache/search-tree-frontend/source-hashes-before.json` and `source-hashes-after.json` both have SHA256 `5D6BB9D4E136B30AD3EAEC02896A350D354692480A516E50A651CBBCD7985479`; their contents matched the independent before/after inventories.
- `docs/verification/2026-09-08-search-tree-frontend.md` has SHA256 `B407A3E9EDA0EF58B263153D64C7265B39778B68A45427D0B8C936D4BC4035B9` at inspection. It records owner full **622/622**, owned **131/131**, build success and the `23:50:57.9503368 +08:00` final receipt. The full 622-case suite and Vite build are **owner evidence**, not newly executed by this reviewer. The 131-case focused set and typecheck were independently rerun as recorded above.

### Remaining gaps and sign-off boundary

This historical signature certifies the pre-pagination frontend revision and closure of its seven reproduced RED cases only; the later post-pagination signature is recorded separately above. Stateful RPC fakes and jsdom do not verify actual backend catalog identity/transaction guarantees, full durable ordered membership on disk, real Worker restart, packaged candidate behavior, native regression, inference latency or retrieval relevance. Those cross-layer/package checks remain with the parent; their current outcomes are not inferred here. GUI layout, physical-device listening, real OS drag/drop and DAW reception were neither attempted nor passed. Arbitrary untested corruption and every possible interleaving are not certified by this finite suite. **All 57 parity gates remain not complete.**

## Historical pre-freeze executed evidence

| Run, China time | Review cases | Actual outcome | Notes |
|---|---:|---|---|
| 23:35:03 | 29 | 23 passed / 6 failed; exit 1; 2.09 s | Five corrupt-response cases plus the durable ghost. Six checked-file hashes identical before/after. Findings sent to parent immediately. |
| 23:36:26 | 32 | 26 passed / 6 failed; 2.65 s | Added bounded retry-order and delete-failure controls. Same six failures. This shell command ended after `Pop-Location`; use Vitest's explicit failure summary, not the enclosing shell exit, for outcome. |
| 23:37:18 | 33 | 26 passed / 7 failed; exit 1; 3.73 s | One additional real App timing failure. Six checked-file hashes identical before/after. New discovery sent immediately. |

An initial typecheck found two optional tuple-parameter typing errors in the **new reviewer harness**. They were corrected only in the reviewer test by normalizing absent RPC params to `{}`. `npm.cmd run typecheck` subsequently passed, including after the 33rd test was added. Those two harness typing errors are not product findings. No tests are skipped or marked expected-failure.

## Historical lifecycle defects — priority P2, now reproduced GREEN

### F1. Successful local deletion can leave a committed durable ghost

- Regression: `delete after a lost save acknowledgment also deletes the committed server node`; failing assertion in review test line 171.
- Reproduction: load a supported empty tree; accept `ghost`; let `save_search_node` **actually commit to the strict fake's durable map**, then reject its response as lost acknowledgment; observe `persistence: failed` with no durable acknowledgment; call `remove("ghost")`.
- Actual: remove returns success locally, but the committed server node remains. It can be returned by a subsequent list/restart. No delete RPC is issued for that node.
- Expected: reconcile uncertain persistence or issue an appropriately idempotent server deletion before reporting durable removal. A failed acknowledgment is not proof of an uncommitted write.
- Cause at controller SHA `0C0F0676…`: the deletion branch chooses server deletion only for `target.durable`; failed/unacknowledged saves remain false. The fake commits real state before throwing, so this is **not** an overpermissive mock or mere schema check.
- Boundary: reproduced against production controller plus a stateful protocol fake; not claimed as an executed packaged-Worker restart test. The parent owns cross-layer verification.

### F2. Deleting an inactive ancestor does not invalidate its in-flight child refresh

- Regression: `deleting an inactive ancestor discards its in-flight explicit child refresh`; failing assertion in review test line 376.
- Reproduction: saved `ancestor -> child` and independent `other`; activate `other`; explicitly refresh `child`, holding the scoped response; delete inactive `ancestor` and acknowledge its subtree deletion; then resolve the child search with `orphan.wav`.
- Actual: App renders `orphan.wav` after the branch was removed. The previous valid active context can be replaced by a result with no admitted tree node.
- Expected: invalidate the pending dependent search or discard its response before changing results/active context once its ancestor disappears. Keep the unaffected active context.
- Cause at App SHA `00E4ABC4…`: `removeNode` invalidates only a removed active/restoring node. `runSearch` checks the sequence but not the surviving parent; `addSearchNode` refuses the missing parent, yet App still publishes response results. Relevant pre-fix locations: `App.tsx:348`, `App.tsx:352`, `App.tsx:446`.
- Scope claim: the request itself correctly used `within_tree_node_id: ancestor`; this failure is **stale response publication**, not evidence of a backend whole-catalog fallback.

## Historical corrupt-response gaps — priority P3, now reproduced GREEN

Five table-driven cases at review test line 133 expect a failed load with no published saved nodes; each actually reports `status: supported`:

1. Unknown options mode `corrupt`.
2. Array-valued options filters instead of a record.
3. Negative selected ID `-1`.
4. 33 descriptors despite the response's `maxNodes: 32`.
5. Invalid advertised bounds: `maxNodes: -1`, `maxRows: NaN`, `maxBytes: "corrupt"`.

These are deliberately injected malformed descriptors/envelopes, **not evidence that the current backend emits them**, that normal searches violate capacity, or that on-disk data was corrupted. Nonfinite values are an in-process decoder/controller boundary probe; ordinary JSON cannot encode NaN. The pre-fix controller checked some shapes and graphs but accepted these values. `contracts.ts` uses a broad numeric record for limits, and `SearchOptions` uses string mode/sort; `canonicalSearchOptions` is not a complete persisted-descriptor validator. The backend's positive selected-ID check was independently confirmed by read-only inspection of `src/sfx_model_kit/search_tree.py`.

Missing parents, self/two-node cycles, duplicate IDs, absent active IDs, negative offsets and nonfinite scroll are rejected successfully. Thus the validation findings are narrow, not a claim that all corruption checks are absent.

## Passing focused controls (26 cases in the final pre-freeze run)

- Parent save acknowledgment precedes child save; a committed parent with a lost acknowledgment leaves child retryable; retry uses the exact original IDs/session IDs, creates no duplicate durable node, then drains the child.
- Failed presentation updates retry via `update_search_node`, never snapshot save/inference; newer edits survive old acknowledgments; retrying an old active update cannot steal the newer active node.
- Undefined/null/malformed/wrong-ID save and update acknowledgments remain failures. Explicit method handlers return their actual values; they do **not** fall through to a success default when an override returns undefined. Unknown RPCs are logged and fail after each test even if production catches their rejection.
- Late list/save/update/delete receipts do not publish after controller disposal; App API replacement ignores the old generation's active tree.
- A new local node survives delayed listing and gets saved; late startup loading cannot overwrite a newer draft or search.
- Durable restore/refinement uses durable IDs after live expiry; missing temporary parent fails closed; failed child restore and explicit refresh stay scoped and do not silently save new results.
- Rename/collapse/subtree actions and active accessibility state are wired; local unsaved descendants are removed with a durable ancestor; failed deletion preserves the hierarchy and supports retry.
- Unsaved admission at the current 100-node bound rejects overflow visibly while preserving earlier failed nodes; no silent eviction. This is the implementation's local unsaved bound, distinct from the contract's 32 durable-node limit.

## Historical pre-freeze hashes and production drift

Final reviewer test SHA256: **`9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4`**. Do not change it to obtain a green rerun.

The following complete hashes were identical immediately before and after the 23:37:18 run (and the five production hashes also matched the 23:35 run):

| Checked file | SHA256 |
|---|---|
| `desktop/src/search-tree-controller.ts` | `0C0F06767C05D312F755BEE08D4518ECB05786CBF3E336EA8FD3CBFE61F74423` |
| `desktop/src/SearchTree.tsx` | `0E14096FC05E64F7544C700B67F0AD0CD01E7DCCF7CA7B1880A29E31B38835AD` |
| `desktop/src/contracts.ts` | `F5E129F70F8091766314CC7944E927B58D9ED2746D7F7FAA416C44421E30EC5F` |
| `desktop/src/search-model.ts` | `616E4D878A1BBF586FD4D06E6C00B724250818F0E3E5174AB473A1302C7D6815` |
| `desktop/src/App.tsx` | `00E4ABC4E73425D4A1CC6A1917B7C758485442766DBB9DC2A6A273FAF30225BA` |
| `desktop/src/search-tree-review.test.tsx` | `9F5B85358D9E4225C8FC8645E318596C87B96FFB1EBA7AB26206E75A28DBCEE4` |

Earlier inspection saw controller `AD9AA31E5C30F4ACA48E288DA5BCF1778E6942E0AFBF99E7DCAEC4F4C672DCA6` and App `EA9B694F76437EF39A1FAEEE31FDD729E47BFA402E3E061D143381A3D3388BB0`. They changed before the first review-test run. Owner tests also changed during the review, without reviewer edits. Stable hashes over a two-second test run do not imply an owner freeze or a full-suite pass. Later owner edits supersede these pre-fix source locations and require fresh hashes.

## Reproduction commands for the unchanged review suite

From `E:\zhaoshangqi\AI\soundseeker-model-kit`:

```powershell
. scripts/dev-env.ps1
$checked = @(Get-ChildItem desktop/src -Recurse -File | Select-Object -ExpandProperty FullName)
Get-FileHash $checked
Push-Location desktop
npm.cmd test -- --run src/search-tree-review.test.tsx
$testExit = $LASTEXITCODE
Pop-Location
Get-FileHash $checked
"reviewExit=$testExit"
```

For any subsequent rerun, require the reviewer test hash above to remain identical; compare production before/after hashes and record the source manifest, test exit code, counts and elapsed times. The final signed run additionally regenerated and compared the entire 70-file inventory to detect additions/removals and matched both pagination owner manifests. If production changes mid-run, label it drift and rerun rather than treating it as final evidence. Parent owns full frontend/cross-layer/package verification separately. Physical audio, GUI layout, real OS/DAW transfer, relevance and original parity are outside this review and remain unpassed; all 57 gates are not complete.

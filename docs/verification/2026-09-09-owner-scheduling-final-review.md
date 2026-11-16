# Owner scheduling final review — 2026-09-09

## Verdict and scope

**No remaining confirmed P1/P2 in this bounded owner-protocol / retained-player review.** RC-F1 and RC-F2 from the historical result-column review are addressed by the inspected source and the independent subsets below. This is not full-product acceptance, packaged-runtime proof, or a declaration that the parent goal is complete.

Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit` (notGit). Authority: `docs/superpowers/plans/2026-09-09-result-columns.md`, including its review-driven protocol dependency; previous original audit and final review remain historical and unchanged. This receipt only follows up the protocol and player fixes, not a repeated original-source/hash/GUI audit.

The parent supplied Python freeze SHA `6f85ab20565896437a9c1ed17c1c67753c5adbee2c97839ca1dbe722320090be`, then confirmed native freeze. The Python SHA matches disk. All 21 tracked production/test files have identical pre-test and post-test SHA-256 values; final comparison: **2026-09-08 19:51:07 UTC / 2026-09-09 03:51:07 +08:00**. No direct agent-freeze acknowledgement is claimed beyond the parent's messages.

Only this new review document is authored. Production and tests were read only; test process temp/cache paths were restricted to the existing E: workspace cache, Python bytecode/cache-provider writes disabled. No installation, build, GUI, original JS execution, original installation/index/audio/auth/license operation, or package launch occurred.

## Confirmed protocol contract

Line references below are relative to the workspace root.

- **Token identity:** optional `owner` is exactly 1–64 ASCII letters/digits/underscore/hyphen, case-sensitive, without trimming or normalization. Missing owner is the legacy domain; explicit null, empty, spaces, Unicode, overlength and wrong types fail. Generation is 1 through 2^53−1. TS validates before reserve and validates the returned scope/owner/generation before submission; cancellation verifies the complete identity/status. Native token/receipt deserialization rejects unknown fields and present-null owner; the Tauri reserve command separately rejects null so `Option<String>` cannot silently turn it into legacy. Evidence: `desktop/src/lib/request-scheduling.ts:20`; `desktop/src-tauri/src/worker/scheduling.rs:57`, `:93`, `:283`; `desktop/src-tauri/src/commands.rs:102`; `src/sfx_model_kit/request_scheduler.py:47`.
- **Wire continuity:** App → DesktopApi → native reserve → scheduling envelope → Python submit retains owner; cancel requests/receipts retain that same owner. Native scheduling fields cannot leak into business params. Ordinary request success responses remain correlated by request ID, not by adding owner to unrelated business payloads. Evidence: `desktop/src/lib/backend.ts:27`, `:51`; `desktop/src-tauri/src/worker.rs:122`, `:291`, `:299`, `:346`; `src/sfx_model_kit/desktop_worker.py:93`. Owner is a scheduling namespace, not an authentication credential.
- **Domain isolation:** native issued/cancelled/admitted/pending state is keyed by (scope, owner); Python latest/cancelled/context and cancellation selection use the same tuple. Equal generations in A and B, legacy versus named owner, or search versus batch do not supersede one another. Reserving a newer token alone does not cancel work. Native validates again under the transport write lock; Python supersedes older work only after admission capacity checks. Evidence: `desktop/src-tauri/src/worker/scheduling.rs:124`, `:194`, `:215`, `:240`; `desktop/src-tauri/src/worker/transport.rs:202`; `src/sfx_model_kit/request_scheduler.py:120`, `:135`, `:168`.
- **Hard bounds, no eviction:** four legacy domains plus at most 1024 additional (scope, owner) domains. Overflow fails before admitting/cancelling new-domain work and never deletes old watermarks. Existing domains and legacy remain usable at the limit. Native retains reservations across worker restarts and seals outstanding outcomes; Python retains per-domain state for its process lifetime. This is a lifetime-domain quota, not 1024 concurrent columns: one runtime using both search and batch consumes two domains; closing a column does not reclaim them. Evidence: native scheduling `:138`, `:252`; Python scheduler `:84`, `:140`, `:161`; owner capacity tests `tests/test_request_scheduler_owners.py:346`, `:382`.
- **Unchanged execution bounds:** native scheduled pending remains 64 total, not 64 per owner; Python still has global request/byte limits, default 32 queued per lane, and reserved control capacity. Adding owners does not create executors or parallel model inference per column. Query and media remain separate lanes; foreground versus batch query fairness remains bounded (after eight foreground selections, queued batch can run). Native admission scans at most 1028 domains; Python cancellation scans bounded live contexts/queues, not unbounded history. Evidence: native scheduling `:215`; Python scheduler `:12`, `:67`, `:140`, `:191`.

## Actual running / queued semantics

The independent Python run exercises the real scheduler threads and encoded worker responses, not independent deferred App promises:

| Scenario | Confirmed result / evidence |
|---|---|
| A running; B admitted with lower/equal/higher generation | A is not cancelled; both publish after the execution gate releases. `tests/test_request_scheduler_owners.py:153` |
| Same owner running generation 1, queued 2, then 3 | Queued 2 is removed without dispatch; running 1 cooperatively cancels; only 3 publishes. `:167` |
| Cancel B while A runs, or cancel running B while A queues | Only B is affected; queued cancellation returns cancelled, running cancellation returns requested. `:185` |
| Busy slot/byte/lane rejection; unknown owner at cap | Rejection does not supersede accepted work or allocate an overflow domain. `:269`, `:346`, `:382` |
| Committed request cancelled later | Receipt remains committed, including after other-owner admission; published effects are not represented as undone. `:331` |
| EOF / wire routing | Existing wire-drain owner test passes; request IDs and retained cancellation watermarks stay distinct. `:416` |

Running cancellation is cooperative: `RequestContext.cancel()` sets the event, checkpoints/commit reject uncommitted work, and committed work cannot be rolled back (`src/sfx_model_kit/request_context.py:11`; scheduler `:251`). It does not promise immediate interruption of a non-cooperative model call. Queued removal is immediate under the condition lock, with a cancellation response; pending bookkeeping is retired after response writing.

Native source tests additionally cover owner-specific reserve/admit/cancel/finish, accepted versus WorkerBusy outcomes, restart sealing and the 64-total pending bound (`desktop/src-tauri/src/worker/scheduling_owner_tests.rs:19`, `:98`, `:129`). The paired real-Python native test asserts capability owner version 1, equal-generation A/B isolation in both search and batch, committed receipt identity, cancel-before-admission, and other-owner survival (`desktop/src-tauri/src/worker/multiplex_tests.rs:341`). That paired test is inspected, not independently rerun here; its sequential checks are not mislabeled as a blocked dual-owner burst.

## Frontend lifetime and retained player

- Every newly created result runtime has a fresh UUID request owner (`desktop/src/app-result-columns.ts:42`). Restore, normal search/paging/refinement, batch, browse/home and startup search pass the captured runtime's owner (`desktop/src/App.tsx:351`, `:414`, `:509`, `:712`, `:819`). Search and batch still use different scopes. Focus itself only changes navigation/cursor, not inference or player ownership (`:596`).
- RC-F2 fix captures the retained donor before main-close/disable, then changes only that donor player's handle to the live replacement main, guarded by API identity and exact old epoch (`desktop/src/App.tsx:604`). The store still retires old runtimes and creates a new epoch/runtime/request owner (`desktop/src/result-columns.ts:119`, `:176`). It does not revive old search callbacks to keep audio alive.
- There is still one bottom-player preview domain. Playback selection is independent of focused result selection, guarded by API and live handle; the preview effect depends on API/file ID, not focus/epoch (`desktop/src/App.tsx:100`, `:324`). Retaining the same donor file therefore does not cancel/re-request its pending preview merely because main ownership changed. Both close-main and disable pending-preview repros pass (`desktop/src/App.result-columns.review.test.tsx:91`).
- API reset and retirement stop/cancel prior requests and replace the stopped batch-control object, so late closures cannot update a new batch via retained control identity (`desktop/src/app-result-columns.ts:57`; `desktop/src/App.tsx:200`). Existing API-reset regression is included in the frontend subset.
- Focused query typing still passes the inactive-result-table render-count regression (`desktop/src/App.result-columns-performance.test.tsx:18`). This is component redraw evidence, not a frame-time/memory benchmark or a claim that all layout measurement disappears.

## Intentional contract changes and non-blocking limits

- Preserve the strict restore correction: cached **切换搜索** activation is distinct from **恢复搜索 / 校验恢复**. Explicit restore does not reuse cached rows in place of full saved/live snapshot validation; audio restore calls seeded opening with `validateSnapshot=true` (`desktop/src/SearchTree.tsx:31`; `desktop/src/App.tsx:636`, `:1089`). Do not restore the old bypassing test assumptions.
- Preserve the API-preview correction: replacement API must not re-preview the old catalog's file ID; cancellation assertions remain valid. Truthful similarity-node labels and selectors scoped to the active external column remain intentional test-contract corrections, not reasons to weaken ownership.
- Owner scheduling and durable fail-closed lifetime safeguards are implementation reliability contracts, not claims that these details were established in the cached original. The previous original-parity gaps (including collapse rank/restore ordering and outstanding visual/native interactions) are not superseded by this protocol receipt.
- Python advertises `schedulingOwnerVersion: 1`. Native's current handshake still checks multiplex/scheduling versions, capacities and lanes, **not owner version** (`desktop/src-tauri/src/worker/transport.rs:236`). The reviewed matching worker implements owner; TS refuses a foreign/legacy reservation. This review does not certify mixed-version bundles. The original ownerless Python validator rejects the extra owner rather than providing a supported downgrade; verify the new packaged worker capability and owned burst explicitly. No confirmed cross-owner cancellation remains in the reviewed matched source.

## Independent validation

1. `.venv\Scripts\python.exe -m pytest tests/test_request_scheduler_owners.py tests/test_worker_scheduling.py -q -p no:cacheprovider` — **163 passed, 23.12s, exit 0**. This is narrower than the agent-reported 232; no claim that all 232 were rerun.
2. From `desktop`: `npm.cmd run test:run -- src/lib/request-scheduling.test.ts src/App.result-columns.review.test.tsx src/App.result-columns.test.tsx src/App.result-columns-performance.test.tsx --no-file-parallelism` — **45 passed / 4 files, 25.77s, exit 0**, start 03:50:09 local. jsdom emitted its existing unimplemented media-pause diagnostic; this is not an audio-device test.
3. **21/21 pre/post SHA matches**, including all frozen native edits and the executed test files listed below.

Parent/agent-reported only: Python 232; native 129 unit tests including 78 worker tests and paired Python integration, plus all-test compile; frontend 797/41 and TS build. Native full rerun and new package preparation remain parent-owned. No cargo/build command was run in this review.

## Remaining gates

- Parent must finish full regressions after all frozen edits and identify the new package/worker artifacts; the earlier unpromoted package is not proof of these fixes.
- Run the new packaged owned burst with A running, B queued/admitted, B-only cancellation, same-owner supersession and exact owner receipts; read back `schedulingOwnerVersion=1`.
- User-authorized native playback/visual/resize/rehome/DAW checks remain manual. jsdom and static source cannot establish actual sound continuity or original visual fidelity.
- No source changes are requested by a confirmed P1/P2 from this bounded pass. Mixed-package compatibility and the intentional fail-closed lifetime quota remain explicit limitations, not silently waived acceptance gates.

## Frozen fingerprint ledger

Paths relative to the workspace root. All hashes are SHA-256 and matched before and after the independent tests.

| File | SHA-256 |
|---|---|
| `desktop/src/lib/request-scheduling.ts` | `51116bb7d2a93ae55271e5b97660ae745a3faf242cb5d5d2d001e3f7a4de5bed` |
| `desktop/src/lib/backend.ts` | `cba3b099f3b686e3b2ca261a1c37ac105dc83aee21cbea934734560dcb8fe4bb` |
| `desktop/src/app-result-columns.ts` | `32d4000a659f41fb2701aea2336190684aec9a3874b019a5fda97531ddf00537` |
| `desktop/src/App.tsx` | `46edfdff465c3eab112b15d3c1b27b9eff6794795b0102e9c72c7f62787c2c58` |
| `desktop/src/result-columns.ts` | `c1aae7a78455be982f10cb5503f514b66b328844981a0bf2b56821f9d3c5e86e` |
| `desktop/src-tauri/src/commands.rs` | `e92256ce7489b24be7bc9c1b502bce439fcab4f9f89ba30905a2c7d7e65237a9` |
| `desktop/src-tauri/src/worker.rs` | `1ee62350aecff150722155a60529f0648814f581a62cf6e5191297d707b5c11f` |
| `desktop/src-tauri/src/worker/scheduling.rs` | `e65e43b08669315e8077865a2eee2bf880db457254416a6707121c42f1b27a73` |
| `desktop/src-tauri/src/worker/transport.rs` | `21e5ac35fd561ec2c6187dc9e66fa9b40f79e6ec38f2796a15bdb0fea59a459e` |
| `desktop/src-tauri/src/worker/scheduling_owner_tests.rs` | `869c767e800532cfe5a2b955d86339413922dffcd524fb958a17ed3d7df3fc31` |
| `desktop/src-tauri/src/worker/cancellation_tests.rs` | `a4d4f010b79266dfeb0d40bc2ed4d236786778142f057b13640cd2911c15c3f9` |
| `desktop/src-tauri/src/worker/multiplex_tests.rs` | `5a9f4f0e77ea3d7051ceb495eb2a7814512d7eb34b184c2164e8a25b5eaac952` |
| `desktop/src-tauri/src/worker/transport/tests.rs` | `cc9a92badf691915f393bdff77713a833acec69238216e42bedbe350391cabe7` |
| `src/sfx_model_kit/request_scheduler.py` | `6f85ab20565896437a9c1ed17c1c67753c5adbee2c97839ca1dbe722320090be` |
| `src/sfx_model_kit/request_context.py` | `05891e3455df481d48edca7536eeca97bd77e1f1bcc46544797002d205b22502` |
| `src/sfx_model_kit/desktop_worker.py` | `ca3ad5efdcb5927f7b3e27f8246a689949c130d7e1a972e5e18eb4a8e9aae58b` |
| `tests/test_request_scheduler_owners.py` | `2c5c3037b61b4118de14341c078492969ba8248d9fd8e1f228997268512aedb0` |
| `tests/test_worker_scheduling.py` | `105b6654ecb593d88ca3dd429baaa1768eec8196aaa0c8acc4f614124bf66ecc` |
| `desktop/src/lib/request-scheduling.test.ts` | `d9ad9962d4688e84892bedb01b8eee828ae71b63ede72ed654db3a892daf1ad8` |
| `desktop/src/App.result-columns.test.tsx` | `b102e52c950e0f7bffc740d2987ada787fafd01e46a3a2abd2e4d727c16ed049` |
| `desktop/src/App.result-columns.review.test.tsx` | `4febd9fbf35deffaec77dcade7aa94f3c594c6164fe57b5fd2302afd2846e886` |


## Addendum — 2026-09-09 03:57 +08:00: owner-version handshake guard

**Follow-up verdict: no confirmed P1/P2 in the guard change. The earlier missing owner-version handshake gate is now closed.** All preceding claims and hashes remain the historical pre-guard record; only that version-specific limitation is superseded here. Full native/package/manual acceptance is still parent-owned.

### Exact change and behavior

- `desktop/src-tauri/src/worker/transport.rs:244` adds `result["schedulingOwnerVersion"] != 1` to the existing compatibility rejection condition. Missing/null, booleans, wrong numbers and string "1" cannot pass as version 1. Existing multiplex/scheduling versions, capacities, lane membership and error checks remain intact. Failure returns the existing matching-package-required error; no legacy fallback or owner stripping is introduced.
- `desktop/src-tauri/src/worker/transport/tests.rs:414` tests valid integer 1, missing owner version, null, false, true, 0, 2 and string "1". The earlier positive handshake fixture at line 379 now includes owner version 1.
- `desktop/src-tauri/src/worker/multiplex_tests.rs:26` adds owner version 1 to the fake worker's default capability response. The real Python owner assertion remains intact at line 348. No scheduling/admission/cancellation semantics changed.
- Exact bounded diff verification: compared all 21 files against the pre-guard ledger; only these three differ, the other 18 still match. Removing the single guard line, the new test function and the two fixture additions **in memory only** reproduces each of the three historical SHA-256 values exactly. No source reversal or source write occurred. All 21 current source/test hashes remained stable across the follow-up test run.

### Evidence and limits

- Read the parent's red log `.cache/result-columns-owner-handshake-red.log`: the new test fails specifically at `verify_handshake(missing).is_err()`, 0 passed / 1 failed. Parent reports exit 101; the log itself does not record the process exit code.
- Read the parent's green log `.cache/result-columns-owner-handshake-green.log`: **130 passed, 0 failed, 20.48s**, including both handshake tests and paired real-Python owner integration. Parent reports exit 0. This is inspected log evidence, not an independent 130-test rerun.
- Independently ran the already-built local test executable, **without cargo or a build**: `.cache\cargo-target\debug\deps\sfx_desk_personal_core-45e743ad6f6ba436.exe worker::transport::tests::handshake_ --nocapture --test-threads=1`. Result: **2 passed, 0 failed, 128 filtered out, 0.01s, exit 0**. The inspected helper uses in-memory transport/router responses; these two tests do not launch a GUI or worker process. TEMP/TMP remained on E:.
- Parent reports the pre-guard full native run at 189 passed / 3 ignored; the post-guard full native rerun is in progress. Neither count is promoted here to independently verified final-suite proof.
- The new packaged owned burst and artifact identity/capability checks remain required. Rejecting an old/mismatched worker at handshake closes negotiation ambiguity, but does not itself prove that a packaged model call cancels cooperatively or that real playback/visual behavior is correct.

### Post-guard fingerprints

Verified 2026-09-08 19:57 UTC. These supplement, rather than replace, the pre-guard ledger.

| Changed file | SHA-256 |
|---|---|
| `desktop/src-tauri/src/worker/transport.rs` | `1ab06171cd4e213e2c7bb23b9b03c8b37ee2333ccf31e4855023278fcce499c0` |
| `desktop/src-tauri/src/worker/multiplex_tests.rs` | `1a10ba1221eab25544fd48feb8a68a9e9e1ef4a8ad8cd50c44211926f9acd4fc` |
| `desktop/src-tauri/src/worker/transport/tests.rs` | `1bf2a39b5261ea53e27eccbbfb99cd7603e7e9715edc4d3c3e07ed7337976755` |

Evidence SHA-256:
- Red log: `022a1fd0b2680ec59373eb6e3367dca7bc9542731b759632f2c341ae71acfc5f`.
- Green log: `dba56b65b22de806814d269aede44591ecb541473ee4dc3c91ea8e919d60ad7c`.
- Executed unit-test binary: `197c1e788bd1e9bc6a814063a2f05f8aaee0e48873636c18403108f8eee10581`.
- Pre-addendum receipt: 15,322 bytes, SHA-256 `8f21d3a837166aea02be0d098ce0096ce47b4bfc462488a1458523f159cc56ac`.

This receipt is the only authored file in the follow-up; no other review, source or test file is changed.

## Addendum — 2026-09-09 04:02 +08:00: packaged verifier sequencing

**The sequencing correction is sound; no confirmed P1/P2 from this follow-up. This bounded review is closed, not the parent package/acceptance goal.**

- The verifier now calls `verify_owner_scheduling(request, process)` exactly once at `scripts/verify_packaged_worker.py:257`, after the existing live-session burst/page/refinement, restore, exact clip-sample and reference-input checks, immediately before EOF at line 258. Its returned evidence is still included in `ownerScheduling` at line 266. Failure still raises an assertion before a successful report can be written; no catch-and-ignore or skipped assertion is introduced by this placement.
- The helper performs six successful new searches (four sequential plus two burst searches), in addition to its deliberately rejected search. The session store defaults to eight live snapshots and evicts oldest entries on publication (`src/sfx_model_kit/search_sessions.py:30`, `:85`). Running that helper before consumers of the original live session can exhaust their fixture lifetime. Moving it after those consumers removes test interference without increasing the cap, refreshing the original session, or weakening fail-closed behavior.
- Current helper assertions still check cancel-before-admission, committed cancellation, named/legacy/batch isolation, exact response-ID coverage, both owner results and foreign cancellation identity (`scripts/verify_owner_scheduling.py:9`). The helper explicitly does not claim deterministic running/queued timing. The later restart check uses the durable tree node and then a newly restored session, not the evictable pre-burst session (`scripts/verify_tree_model_free_restart.py:15`). Post-EOF clip/reference persistence and clean-exit assertions remain present.
- Independent checks: static AST parsing of the verifier/helper and a single-call-before-EOF assertion passed; source/helper hashes stayed stable during review. No verifier, worker, package or heavy test was executed. No prior verifier/helper copy or hash was captured in the earlier receipt, so the historical “move-only / helper unchanged” diff provenance remains parent-reported; the current sequencing and assertions are independently inspected.
- Parent reports full native 190 passed / 3 ignored, exit 0, and a new package with owner capability 1. The corrected packaged verifier is still running at this review cutoff; its green result and full package hashes are not independently certified here.

Current SHA-256: verifier `fa13e8ed06c40ddec98a47332ad58b1852cafac6a1a6912bd891c74d22176b3c`; helper `25a52ee9ec4fd225232a6ffc30921668d64c218616f043e93cd4477e39fb9d34`. Pre-addendum receipt: 19,589 bytes, SHA-256 `3bb096fdfd6e8194c4ed518ac922d95a6099a4527a70c2c5821ecfb4143ea404`. Only this receipt is authored; historical entries remain intact.

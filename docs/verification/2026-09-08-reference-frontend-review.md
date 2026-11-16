# R2C independent frontend boundary review — 2026-09-08

Status: **PASS for the bounded frontend review at the final owner snapshot**. The unchanged 40-case independent review and six adjacent suites pass: **233/233 tests, 7 files**, exit 0. All 64 frontend source/test/style hashes match before and after the final run. Both previously reproduced cleanup-retry findings are closed against this snapshot; no confirmed open frontend defect remains within this review's coverage. Production and owner tests are reviewer-read-only. Owned changes are this report and `desktop/src/reference-boundary-review.test.tsx`; evidence is under the project's E-drive `.cache`.

## Reproduced native RED, now passing after owner changes

At 22:33:47 Asia/Shanghai, the independent test-only run reported **3 failed / 3 tests**, exit 1. Log: `.cache/reference-frontend-review-cancel-red.log`.

- `keeps cancel-requested native work cancelling and Start disabled until terminal status`: a `running` job with `cancelRequested: true` removes the cancelling status, enables Start, and is not polled to terminal after cancellation acknowledgement.
- `new File cannot start while previous native cleanup is pending acknowledgement`: replacing a native reference with a browser File enables Start and actually dispatches `begin_reference_upload` before cancellation acknowledgement.
- `new File cannot start while previous native cleanup is running cancelRequested`: the same new upload dispatch occurs after cancellation is requested but before the old job is terminal.

Minimal fix direction reported to the frontend owner: keep ownership of the pending cleanup and its old job, serialize subsequent preparation behind it, and retain cancelling state / disabled Start until that job is confirmed terminal. A cancellation request acknowledgement is not terminal completion. No production fix was made by this reviewer. The owner subsequently added retirement queue / terminal waiting; all three unchanged native regressions passed in the 22:38:49 and 22:40:28 reruns. They are **not current open defects**.

These are fresh reproductions, not the earlier dialog-unmount, UTF-8 filename-cap, or one-hour sentinel issues. Those earlier fixes are present in the inspected current modules and are not reported as new open defects.

## Reproduced DOM-upload cleanup retry RED, now closed

At 22:41:30 Asia/Shanghai, `.cache/reference-frontend-review-upload-retry-red.log` records **2 failed / 38 deliberately filtered-out cases**, exit 1:

- `failed DOM upload cleanup retries cancel_external_reference and unlocks only after terminal`
- `failed DOM upload cleanup retries external_reference_status and unlocks only after terminal`

Both use the actual browser File uploader and FileReader, hold the `start_reference_upload` response, cancel through the real picker, and return `{released:true,pending:true,jobId:"retry-owned-job"}`. At the RED snapshot, a temporary cancellation/status failure produced an AggregateError. After the mocked service recovered, clicking `重试参考清理` made no new cancellation/status RPC and Start remained disabled even after terminal status would have been available. The retirement queue retried the already rejected upload promise rather than retrying its cleanup operation.

Minimal fix direction reported to parent: retain a retryable cleanup operation with the old upload token / known job, not just the settled rejected preparation promise. Start must remain blocked while that cleanup is pending or failed and unlock only after the retained job is terminal. The final owner implementation attaches a stateful `retryCleanup` operation to the upload AggregateError and retains it for explicit retry. Both unchanged independent tests pass in the final combined run: retry issues the relevant RPC again, Start stays blocked while the job is nonterminal, and terminal confirmation unlocks Start without reviving the obsolete start response. Production remains reviewer-read-only.

The immediately preceding 22:40:28 run passed **38/38** cases in `.cache/reference-frontend-review-upload-current.log`, including actual DOM upload lost-start cancellation and replacement waiting for terminal. The earlier expanded run's lone Studio lookup failure was a reviewer fixture error (missing saved-project identity), corrected only in the owned test harness; it is not a product RED.

## Commands and boundary

Every shell command sources `scripts/dev-env.ps1` (or `../scripts/dev-env.ps1` from `desktop`). Initial reproduction:

```powershell
. ..\scripts\dev-env.ps1
npm.cmd run test:run -- src/reference-boundary-review.test.tsx --reporter=verbose
```

No installs, network, authentication, original installation/index/audio edits, backend/build changes, GUI/browser/DAW operation, clipboard, or OLE. Tests use existing dependencies with jsdom, mocked API/media boundaries, and pure helpers. They do not prove native File drops, device playback, audible quality, or packaged acceptance.

## Bounded coverage now implemented

- Native cancellation request versus terminal completion; pending cleanup and running cancellation block a replacement File's upload dispatch.
- Real File upload lost-start cancellation/replacement: receipt-owned job, terminal waiting, and late start completion rejection. Temporary cleanup failure and explicit retry are independently exercised.
- Running preparation survives modal close and completes while hidden; App's active reference/search persists while audition unmounts. An old preview/play completion cannot replace reopened audition.
- Old native chooser, native start, and real upload-begin responses cannot revive after replacement, API A-to-B-to-A, or unmount; cleanup is routed through the originating API.
- Old status success/rejection, preview API/hash reuse, and late playback after API/hash replacement cannot revive old state or pause the fresh authorized audio element.
- Actual App source/region/Studio elements remain untouched by reference preparation, an unauthorized `playing`, a resolved play promise, or `play`; one authorized `playing` claims playback and repeated events do not reclaim it.
- A valid 255-code-unit Chinese filename (over 255 UTF-8 bytes) uploads verbatim without reading `File.path`; multiple Files, forged File-shaped objects, path names, and URL names fail before RPC.
- Exact version/job/SHA checks and both one-hour-plus-one-frame sentinels reject audition but still permit App reference search without rerunning preparation; the exact one-hour preview is accepted without autoplay.
- `{released:true,pending,jobId?}` works without an invented token field. Global File navigation suppression leaves mixed Organizer custom MIME events untouched; actual collection and playlist drop handlers still issue only their own mutations.

## Handoff boundary

The independent file is unchanged and frozen at 40 passing cases. The requested frontend review/freeze is complete for the final hashes below. Backend/native verification, typecheck/build, candidate packaging, and packaged acceptance remain the parent's responsibility and were not rerun or independently certified here. Any later production or owner-test changes invalidate this specific freeze and require another rerun. No feature expansion or production changes were made by this reviewer.

## Latest combined verification and content snapshot

The earlier 22:45:19 Asia/Shanghai combined run completed in 11.18 seconds: **230 passed / 2 failed, 7 files**, exit 1. Its only failures were the two DOM-upload retry cases above; the six adjacent suites contributed 192 passing cases. Historical log: `.cache/reference-frontend-review-current.log`.

The final owner-fix rerun started at **22:49:44 Asia/Shanghai**, completed in **8.11 seconds**, and passed **233/233 tests in 7 files**, exit 0: **40 independent + 193 adjacent**. The additional adjacent case belongs to the updated owner test file. Final log: `.cache/reference-frontend-review-final.log`. The independent test file was not weakened or otherwise changed for the green rerun.

```powershell
. ..\scripts\dev-env.ps1
npm.cmd run test:run -- src/reference-boundary-review.test.tsx src/ReferencePicker.test.tsx src/ReferenceAudition.test.tsx src/reference-input.test.ts src/App.reference.test.tsx src/WaveformPlayer.test.tsx src/Organizer.test.tsx
```

All **64 frontend source/test/style file hashes** were unchanged across the final combined run, with no additions, removals, or changed entries. Final manifests: `.cache/reference-frontend-review-final-before.json` and `.cache/reference-frontend-review-final-after.json`. Machine-readable result: `.cache/reference-frontend-review-final-freeze.json`, completed at **2026-09-08T22:49:53.2388523+08:00**, `testExitCode: 0`, `changedEntries: 0`. The earlier RED manifests remain in `.cache/reference-frontend-review-run-before.json` and `.cache/reference-frontend-review-run-after.json` for traceability. This establishes the content tested, not a promise that concurrently owned files will remain unchanged. No further speculative cases are planned.

| Reviewed file | SHA-256 at latest combined run |
| --- | --- |
| `desktop/src/ReferencePicker.tsx` | `C122E853E8BAADF8F5A9953302A823A22B20815C815D7AEDE457CE73E8B70948` |
| `desktop/src/ReferenceAudition.tsx` | `2B05C96E62B5F294555B0A0077A351032989286A713D4980682EB6D6929E8D37` |
| `desktop/src/reference-input.ts` | `D8EF7FBB0A9CCBE8654C073CCD10B137E982E01F283DA9C15A457B0173D3DC18` |
| `desktop/src/reference-lifetime.ts` | `9FFE034170ABE611D841C16DC2160332F8655FDAE1554B17D1EFC17AA9042D96` |
| `desktop/src/App.tsx` | `20D47EFCAC4D2507B3DCE900520C7030F5BE1594248F1F594046B4D28BD73DC7` |
| `desktop/src/reference-boundary-review.test.tsx` | `34B7EEFC67270128C8961D1047EB272D00D85779302EE90AD6A609B11A5D6239` |

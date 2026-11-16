# Reference input: independent bounded review

Date: 2026-09-08 (Asia/Shanghai). Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit`, not Git.

Approved scope: `docs/superpowers/plans/2026-09-08-reference-input-preview.md`.
Owned edits are only `tests/test_reference_input_review.py` and this report. No production files were edited.

## Result

**18 passed in 229.86 s (3:49), exit code 0.** The corrected review test file is frozen and ready for the parent's full integrated backend suite. No current production defect was confirmed within this bounded review; no production fix is requested.

The earlier `deferred`/`pending` contract mismatch is **closed, not an open finding**. Neither collection errors nor obsolete test assertions constitute product RED. No source rollback or deliberately incompatible test was used to manufacture RED.

## Reproduction and logs

Run from the workspace root, using the existing project interpreter; no installation or persistent configuration changes:

```powershell
. .\scripts\dev-env.ps1
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -B -m pytest tests/test_reference_input_review.py -vv --tb=short --durations=8 -o faulthandler_timeout=60 --basetemp=.cache/reference-input-review-current-tmp -o cache_dir=.cache/reference-input-review-pytest 2>&1 | Tee-Object -FilePath .cache/reference-input-review-current.log
exit $LASTEXITCODE
```

Interpreter confirmed by pytest: Python 3.11.9, pytest 9.0.2, `E:\zhaoshangqi\AI\soundseeker-model-kit\.venv\Scripts\python.exe`.

| Log under the workspace | Classification |
| --- | --- |
| `.cache/reference-input-review-current.log` | Authoritative corrected 18-case run: 18 passed in 229.86 s, exit code 0. |
| `.cache/reference-input-review-venv-red.log` | Obsolete test run: 14 passed, 2 failed in 305.86 s. Both failures were `KeyError: 'deferred'` in the review test after the production receipt had already changed to `pending`. Not product RED. |
| `.cache/reference-input-review-red.log` | Collection error from the system interpreter: package import unavailable. No product test executed. |
| `.cache/reference-input-review-execution-red.log` | Collection error from the system interpreter with `PYTHONPATH=src`: `onnxruntime` unavailable in that interpreter. No product test executed. |

Log names containing `red` do not override these classifications. The parent's separately started run that loaded the old test is also obsolete, not evidence against frozen production. Parent/module-owner totals are not included in this review's count; the parent owns the subsequent full integrated backend run.

## High-value regression coverage

| Cases | Boundary exercised | Assertions beyond admission/schema checks |
| ---: | --- | --- |
| 2 | Running reference audition versus running ordinary preview cancellation | Real worker JSON envelope, scheduler, request context and service dispatch; cancelling either media scope leaves the other preview and concurrent real vector search usable. Cancelled generation cannot be reused; the next generation succeeds. |
| 2 | Queued reference audition cancellation/supersession | While ordinary preview owns the media lane, an explicit cancellation or newer reference generation removes only the old reference request. It never reaches the decoder. Ordinary preview and a batch-scoped vector search succeed. |
| 2 | Release during actual preparation's source-copy phase | Pause the real preparation worker immediately before its source read. Release reports its own pending job, revokes restart admission, and retains identical source bytes. Completion or explicit cancellation makes the next store operation reclaim only the terminal released staging source. |
| 1 | Lost-start-response cleanup contract | With real preparation blocked in inference, the real release RPC identifies the pending claim's exact job ID, while keeping its source present. |
| 1 | Unclaimed token versus unrelated active job | Releasing an unclaimed upload reports no pending job and does not borrow/cancel an unrelated preparation. That preparation completes and its vector searches successfully. |
| 3 | Actual audition-cache failure | Missing synthetic source, changed source SHA, and an injected decoder failure preserve the exact completed descriptor, usable vector ranking and pagination. Source validation fails before decoding, and failed generation leaves no published/staging WAV. |
| 2 | Unknown/evicted preview job | Lookup fails before cache initialization or decoding. Job eviction also removes its private source mapping; the already saved public descriptor still performs actual vector search without CLAP. |
| 1 | Eight contending upload initializers | Observe all eight callers entering the real lock; they share exactly one actual upload store/recovery owner, and a token created through one returned instance is recognized through another. |
| 2 | Lazy preparation/upload constructor versus close | Pause constructor publication while close waits on the existing lock. Close receives and closes that exact instance; later lookup cannot construct a replacement. Both threads terminate. |
| 1 | Preview source lookup versus close | Pause after private completed-source lookup, close the service, then resume. Preview rejects the stale acquisition without constructing a cache or decoding; the retained completed snapshot stays unchanged. |
| 1 | Close during uploaded inference | Model the bounded preparation join returning while inference remains active. Close requests cancellation without deleting the active source; after inference returns, the job becomes cancelled and repeated store close removes the terminal source. |

Fixtures reuse `test_reference_preparation.cache_root`, `harness`, `wait_done`, `test_desktop_service.service`, `test_desktop_store.fixture_store`, and the existing in-process `RunningServer`.

Synchronization uses events, the existing lock wrapped for observation, and bounded joins/queue waits. There are no sleep-based attempts to win a race. The inherited `wait_done` helper polls explicit terminal state with a deadline.

The tests use the **actual** Python worker framing/scheduling, scope watermarks, service dispatch, preparation job lifecycle, upload file ownership/cleanup, audition SHA validation/publication, and SQLite/vector search. ONNX inference and FFmpeg execution are deterministic seams: the preparation harness supplies a normalized embedding, and the audition seam writes a small valid stereo WAV. Ordinary asset preview is a checkpoint-aware blocking seam in scope tests. Therefore these are not external packaged-worker or real-decoder tests.

The close-during-inference test replaces only that worker instance's `join` with a return-only observer to represent exhaustion of the existing two-second budget. It verifies the subsequent ownership/lifetime decisions, **not** measured shutdown timing or forced termination of model inference.

## Closed integration risk

At initial inspection, `ReferenceUploads.release` returned `deferred` without an own-job ID, while `desktop/src/reference-input.ts` (`releaseUpload`) required a boolean `pending` and, when pending, the upload's `jobId`. That combination would reject cleanup receipts and prevent recovery of the correct cancellation target after a lost start response.

The upload owner fixed the production contract before the first executable review run. Frozen `src/sfx_model_kit/reference_upload.py:550` now returns `pending` and the claim's own `jobId`; `src/sfx_model_kit/desktop_service.py:558` forwards that receipt unchanged. The lost-start regression passed in the first executable run. The two failures in that run were this review's stale `receipt['deferred']` assertion, now corrected to `pending`/`jobId`.

The minimal contract correction is therefore **already present**. No additional production fix is requested. The added unclaimed-token regression checks the equally important inverse: cleanup must not discover or cancel some other active reference job.

## Parent changes reviewed read-only

- `reference_preparation.py`: lexical display-name validation, job-private `_sources`, detached completed descriptors, failed thread-admission rollback, and source-map eviction together with job history. Completed/retained lookup is required before audition; vector-search descriptors do not acquire a source-path field.
- `desktop_service.py`: shared lazy-owner lock and closed gate, upload dispatch and display-name forwarding, private preview lookup, cache initialization after a second closed check, and preparation-before-upload shutdown ordering.
- `request_scheduler.py`: `reference_preview` maps only to `preview_external_reference`; audition remains in the media lane, upload RPCs remain in maintenance, and scope-local cancellation uses existing request contexts rather than job cancellation.
- `desktop/src-tauri/src/worker/scheduling.rs`: the fourth enum scope has four-element issued/cancelled/admitted/pending storage, strict audition method validation, and coverage in the native reservation/method tests. Rust was inspected, not independently rebuilt or executed in this bounded review; the parent's native results remain separate evidence.

## Frozen-source identity

SHA256 snapshot read at 22:17:57 +08:00 and compared again after the successful final run: all seven inputs unchanged. These are read-only review inputs, not files owned by this reviewer.

| Workspace-relative input | SHA256 |
| --- | --- |
| `src/sfx_model_kit/reference_preparation.py` | `279714CFEBE97AAB69B710FF56E17657BFE77A939B391B069BCEF34D21427340` |
| `src/sfx_model_kit/desktop_service.py` | `0B12C78C7B3F5E90EA8AC6CE172CEDF0219CE56FA342AEDCE07437CF4210A628` |
| `src/sfx_model_kit/request_scheduler.py` | `00A29CAC912130AB7B100BEAB582E1513C15AEE54C91C38F44A7AA318DE82AAC` |
| `src/sfx_model_kit/reference_upload.py` | `8E7D696A37F712479B369A1DE3743F3779530C5B90ED749AF9EEC73E8B5F6FD4` |
| `src/sfx_model_kit/reference_preview.py` | `DBF0A09B80370152E4C7839EF883F6DB78364638E309860A0E367B695AA8F20E` |
| `desktop/src-tauri/src/worker/scheduling.rs` | `9D70A868C926EBA4A9E7BB16E322D57B222623C63ACECB5436CE4CE7A99CE0DF` |
| `desktop/src/reference-input.ts` | `320197BA4CB09895EDAC7F64AD30A3758E3969388F0BC7825A97AAB0E85D1D4B` |

## Boundaries and remaining gates

- All review shell commands first source `scripts/dev-env.ps1`. Review logs, bytecode/cache and synthetic source/SQLite/WAV fixtures stay under the E-drive workspace. No original installation, index or user audio was edited; missing/changed audio cases mutate only generated fixtures.
- No installs, persistent configuration edits, authentication/login changes, GUI/browser/native-app/DAW/clipboard/OLE operations were performed. An inherited team-index hook was attempted initially and failed on sandbox/auth access; it was not retried or escalated and supplies no review evidence.
- No real model quality, real FFmpeg decoding, native playback, OS drop routing, REAPER receiving, audible/perceptual quality, packaged application lifecycle, frontend integration, performance percentile, or full-regression coverage is claimed. These remain separate owner/parent/manual gates.

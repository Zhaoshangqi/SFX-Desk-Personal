# First-use latency implementation plan

**Goal:** Preload search resources without blocking the window, and display exact multichannel waveforms before playback conversion completes. Diagnose added-library state read-only for the next phase.

**Architecture:** Keep search ranking, full membership, source identities and schema8 unchanged. A cancellable worker-local warmup runs isolated stages without creating search history or result nodes. Existing preview RPC gains a waveform-only first phase, then an identity-bound complete phase on the same cancellable media lane. Complete preview remains backwards compatible.

**Tech stack:** Python/ONNX/SQLite backend, React/TypeScript/Tauri desktop. Existing dependencies only; all tests and candidates stay on E.

## Status

- Completed: Verify selected1925 package and inspect startup/preview paths. New-library investigation completed read-only; no original app/index/source or actual-profile writes. The personal app exited independently during the work; no app was stopped by this task.
- Completed: Implement fail-first warmup and two-phase preview, with foreground cancellation, singleton model initialization, exact waveform caching and frontend lifetime tests. Review identified and fixed early source binding and bounded waveform reads.
- Completed: Validate unchanged ranking, first-use timings, multichannel/clip correctness and packaged worker regressions on isolated profiles. Seven source runs and four frozen old/new queries match top50/score/translation/count. Five real previews match exact peaks/PCM; synthetic package scan/UCS/clipping/reference/restart passed. Full-suite/desktop limitations are recorded in the verification document.
- Completed: Publish1040 side-by-side candidate and update fixed launcher after verification; preserve existing schema8 profile and old1925 package. Report restart requirement plus added-library diagnosis. Metadata extraction and completion-driven facet refresh are explicitly deferred to the user-requested next phase.

## Implementation slices

1. `search_warmup.py` and tests: named callbacks, delayed one-shot start, thread-safe status, cooperative cancellation through RequestContext, close/failed-stage behavior. Parent integrates DesktopService model locks, cache preparation and desktop worker startup. Warmup does not load audio encoder/UCS or make synthetic searches. Foreground AI and scan requests cancel remaining background stages. No model download.
2. `waveform_preview.py`, DesktopService preview and backend tests: `preview(file_id, phase="waveform")` returns source-bound exact peaks with empty path; full-v3 cache may return ready audio immediately. Following `preview(file_id, source_identity=...)` converts playback, reuses trusted waveform cache and refuses changed sources. Unsupported SoundFile codecs use the previous complete-preview fallback. Cancellation preserves source and cleans only owned partial output.
3. App/WaveformPlayer and frontend tests: display first-phase waveforms before audio exists, keep waveform selection/zoom stable when audio arrives, preserve autoplay intent without playing empty/stale URLs. Cancel old phase on selection/API changes; reject mismatched complete response. Existing mocks/legacy full responses avoid redundant second requests.
4. Profile and publish: read-only SQLite backup of a stable owned baseline into E QA; compare existing screenshot controls and all phase peak/PCM/identity outputs; build a new candidate with existing data-location binding. Actual-profile writes and whole-library rescans are out of scope.

## Validation commands

Use `. ./scripts/dev-env.ps1` before commands. Python: `.venv/Scripts/python.exe -m pytest tests/test_search_warmup.py tests/test_waveform_preview.py tests/test_preview_cancellation.py tests/test_preview_identity.py -q`. Frontend: `npm.cmd run test:run --` with added phase-specific suites, then existing workbench/playback/transfer suites; `npm.cmd run build`. Package: `scripts/build-personal.ps1 -CandidateName <new timestamp> -DataRoot E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`, then isolated `scripts/verify_native_packaged.py` and `scripts/verify_packaged_worker.py`.

No performance claim is made from only a successful build. Measure the first-waveform response separately from final playback and distinguish model cold start from warmed first user query. No new dependency/GPU installation or approximate ranking in this scope.

# Selection audition and startup performance

## Changes and scope

- Selection audition no longer waits for the 300 ms durable-export debounce, an original-file read, and an extra FFmpeg conversion. The current native API requests a bounded stereo 48 kHz PCM16 region from the already-loaded local preview on the independent audition executor. Original-rate/channel DAW exports remain on the existing, source-validated durable clip path.
- Space pressed before region preparation finishes queues one playback intent. A second Space, Stop, a range edit, source/API replacement, inactive player, or unmount cancels that intent. A late response cannot revive it. Each restart begins at the selection's start; media is physically bounded, not stopped by a coarse UI timer.
- Legacy APIs and selections made without a complete preview retain the existing clip-based route. An idle, not-yet-ready legacy selection can promote once its full preview arrives; an already-ready or active legacy clip is not replaced underneath playback.
- A normal click outside the selected range clears it and seeks to the click. An inside click preserves it. Actual dragging, including dragging out and back near the anchor, is not mistaken for a click. Clicking the waveform takes keyboard focus away from text editing so Space controls playback.
- Startup removes repeated temporary-object allocation and fixed-size accounting for eligibility-cache rows. It does not bypass scope, full snapshot membership, source signatures, or cache revision validation.

Production audio, original SoundSeeker installation/indexes, searches, and database contents were not changed by testing. All builds and test artifacts stay on E:. No dependencies were installed. Runtime checks use small synthetic profiles; large-catalog timing uses an isolated SQLite backup.

## Evidence before native packaging

- New audition and outside-click regression tests failed against the old component: 9 failed, 73 passed. Additional out-and-back drag, waveform keyboard focus, and late-full-preview arrival cases each failed before their fixes.
- All 68 frontend test files passed: 1,315 tests in 182.46 seconds with `--maxWorkers=2`. After the final guarded idle-promotion change, the focused audition, media, and application reference-playback suites passed: 95 tests in 12.86 seconds. TypeScript checking passed.
- The first full frontend run exposed an outdated reference-player mock returning whole-preview data for every phase. The mock now implements the region phase; the application playback-handoff test passes without weakening its assertions.
- Parent independently reran 122 primary-eligibility tests, 152 region/scheduler/original-clip tests, and then 87 region/scheduler tests after the snapshot-duration edge fix. All passed. The edge fix permits an original-duration endpoint whose rounded frame is present in the slightly shorter proxy, while rejecting beyond-snapshot/unavailable-frame requests without clamping.
- The backend agent also completed 440 Python audio/preview/scheduler regressions and 85 Rust worker tests. Native QA safety self-tests: 42 passed. These are separate from audible output-device or REAPER acceptance evidence.
- The independent frontend review found no concrete P1/P2 ownership, cancellation, selection-click, drag, or focus regressions. Parent reviewed the backend and requested the tested snapshot-duration correction before packaging.

Logs: `.cache/region-audition-red.log`, `.cache/region-click-red.log`, `.cache/region-focus-red.log`, `.cache/region-arrival-red.log`, `.cache/region-full-frontend-final.log`, `.cache/region-arrival-green.log`, `.cache/qa-primary-final.log`, `.cache/qa-region-final.log`, `.cache/qa-region-edge-final.log`.

## Timing interpretation

- Synthetic 12-second, 96 kHz, four-channel source; loaded complete proxy; 2.625-second selection. Seven backend trials: old durable-clip route median 446.13 ms; new region miss 15.65 ms; hit 3.89 ms. The miss outlier 292.80 ms is retained. These numbers exclude the frontend's removed 300 ms debounce, IPC, WebView decoding, and audio hardware latency. Full details: `docs/region-audition-backend-verification.md`.
- Isolated 157,774-file database, 157,738-file workspace, 141,858 eligible results. Three paired fresh-process requests with valid persisted eligibility cache: median 1,194.6 to 1,069.9 ms (10.4%). Without that cache, medians remain about 3.25 seconds; no cold-cache improvement or instant-open guarantee is claimed. Full ranking and signature hashes are unchanged. Details: `docs/verification/2026-09-11-startup-catalog-allocation.md`.
- Read-only production inspection confirmed the existing eligibility cache is accepted for 157,774 rows, with trusted schema and revision. This inspection used `mode=ro`, `query_only=ON`, and only the cache loader; it did not construct a live service or rebuild anything. No personal-edition process was running at the inspection.

## Package acceptance

The candidate is `portable-candidates/region-startup-20260911-v1/SFX Desk Personal`. Both the Python worker and Rust app were rebuilt, including the strict seven-lane capability handshake. Build, TypeScript, Vite, and offline Rust release compilation passed. The linker emitted its existing informational library-creation warning.

- App SHA-256: `943afab35e07c91b5345021bf4c5d52306f7687d4a6a4ccbee5fca5202ac7cab`.
- Worker SHA-256: `8039f84c418941ec30877ec0203acd50a517af734e89580d2630c5678330b3eb`.
- The package sidecar binds the existing `personal-data/default` profile. Runtime QA explicitly overrides that binding with an isolated three-file synthetic profile and verifies the effective health identity before harness actions. The root `Start-SFX-Desk.cmd` now points at this candidate; the preceding candidate is retained. Production was not launched or rescanned.

Native player verification passed in `.cache/startup-workspace-qa-20260911-9973a117cf/library-progress-ui-634a4570618046468bb9dfda8cd7739a/report.json`:

- Real region audio starts while the harness withholds the actual durable-clip response and the DAW clip button is still disabled. The response is subsequently released and the genuine original-quality token enables transfer controls.
- Space to the native HTML media `playing` event: **23.8 ms**; region RPC: **13.7 ms**. These are a one-second synthetic fixture and loaded/cached local preview, not output-device latency. The first run observed 24.2/15.0 ms respectively. Audio is muted during QA; this is not a listening or physical loopback measurement.
- Pause, restart from the selected start, end stopping, loop wrap, zoom/reset, Stop, outside-click clearing/seeking, focus, and subsequent full-file Space play/pause pass. The broader synthetic scan-progress, category-refresh, workbench/navigation, and layout checks also pass.
- First full native run had already passed all player checks but failed a later layout assertion because the returning workbench's category count request was still in flight. The successful category RPC arrived about 36 ms later. The verifier now waits for every category bar to finish, retaining the existing strict geometry/readiness assertions. No product-side workaround or timeout increase was made. The initial report is retained at `library-progress-ui-84d92cc1bfdb4668bf80e8d3e2c17c7b/report.json` under the same profile.

Native empty-history verification passed in `.cache/region-startup-ui-20260911-d1e907b990d3/library-progress-ui-e297a69df2e041ca86fec60a111b332e/report.json`: deleting the last history entry still shows all three real fixture records; a reload with the startup response deliberately held preserves an unsent typed draft and then displays all records after release. Both player and empty-history screenshots were inspected.

Fresh-process first-material observation passed in the same isolated profile at `library-progress-ui-4bed1aa3a2ba47d8bfe9040a619c6b11/report.json`. The measurement includes CDP attachment and owned-process setup and uses three synthetic rows, so it is not a 157,774-row first-paint guarantee. These native runs disable search-model warmup to isolate the tested paths; the production default is unchanged.

All native reports verify unchanged source hashes and cleanup with no remaining owned processes. No clipboard operation or actual drop into the user's REAPER session was performed. The synthetic malformed-iXML fixture intentionally retains its expected partial metadata error; it is not a production-library error introduced by this change.

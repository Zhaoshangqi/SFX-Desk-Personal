# Player, history and first-material visibility

**Goal:** Make bottom-toolbar behavior verifiable, restart selected playback at its start, compact the existing history area, and reduce genuine initial-material latency without changing library/search scope.

**Architecture:** Keep the existing four regions. Player transport owns Space outside text editing and exclusive dialogs; selection bounds govern playback and repeat only when loop is checked. Saved history entries use compact single-line rows with secondary actions from a dedicated inline tools entry or action focus/editing, rather than persistent action blocks. Selection or title hover must not obscure the title. Startup changes must retain authoritative workspace/index checks; no stale interactive rows masquerading as current results.

**Stack:** Existing React/TypeScript, Tauri/Rust, Python/SQLite; no dependencies or installation changes.

## 1. Investigate (completed)
- [x] Trace waveform actions: prepared clips and transfer callbacks exist; ordinary transport ignores selection and focused controls own Space.
- [x] Native old-package regression reproduces Clear-focused Space failure with a real prepared 0.2–0.65s clip. Player unit regressions cover selection restart/end.
- [x] Compact history currently consumes three lines; preserve name/count at idle and reveal action overlay only on hover/focus/editing, not merely selection.
- [x] Isolated large-catalog profiling finds eager SciPy import costs about 0.64s; full eligibility and identity validation remain necessary. Raw Rust browse would change semantics and is rejected.

## 2. Implement (completed)
- [x] Add red-green player and shortcut regressions; 235 tests across eight suites and typecheck pass. Independent review found one delayed region-ended ownership issue; added a failing regression and fixed it (119 focused player tests pass).
- [x] Add compact history regressions, preserve persistence errors, rename focus, parent/child navigation and all existing actions. Source geometry and v1 native geometry pass; adjusted integration expectations to the new keyboard/reveal contract.
- [x] Defer SciPy until resampling; 18 import/numerical tests and 115 related tests pass. Preserve all eligibility, ranking and scope checks. Rebuilt the packaged worker for native verification.
- [x] Parent implements async single-flight worker prestart before WebView construction; 2 focused and 85 worker tests pass. This sends no synthetic query or metadata scan.

## 3. Verify and deliver (completed)
- [x] Full frontend 66 files / 1290 tests and typecheck pass. Final CSS pointer bridge additionally passes source/native geometry. Relevant Python and Rust checks recorded; broader Python has one existing external-reference cancellation-order failure, not changed here.
- [x] Rebuilt worker and fresh v1 candidate; native controls/layout/workspaces/path/index checks pass. Fresh v2 includes the independent-review ownership fix; validation underway.
- [x] Final V4 hidden/muted desktop passes Space, selection bounds/loop, history layout, startup/reload. Final empty-history test exposed a title-hover interception in V2; product fixed and native retest passes. DAW drop acceptance remains explicitly unverified; user's REAPER was not operated.
- [x] V1 and V2 complete native runs pass with unchanged source hashes, cleanup exit 0 and no remaining owned PIDs. QA/cache artifacts stay on E; production/original profiles are untouched. Startup and empty-history runs must retain these same guards.
- [x] Publish verified V4 launcher target, usage instructions and complete evidence in `docs/verification/2026-09-10-player-history-startup.md`. First-material observation 2718ms on three synthetic files; do not promise instant large-library startup.

Acceptance: no whole-file continuation when a range is selected; ordinary focused buttons must not accidentally execute on Space; text inputs still accept spaces; compact rows keep useful count/mode visible without an extra operations disclosure. Startup latency statements must identify their measurement boundaries; do not promise literal zero-time startup.

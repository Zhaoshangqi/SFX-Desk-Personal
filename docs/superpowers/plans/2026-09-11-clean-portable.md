# Clean Portable Distribution Implementation Plan

> For agentic workers: use subagent-driven-development for bounded independent implementation, with parent integration and verification. No git commits or branches are requested; this project is not a Git repository.

**Goal:** Deliver a fresh Windows x64 ZIP that starts from its own folder, includes all application runtimes and AI models, and scans the new user's audio library without the author's profile or development environment.

**Architecture:** A separate `portable-distribution` Rust feature selects strict package-local data, worker and WebView2 resources. Frozen Python resolves only bundled decoding resources. A new packaging script assembles a fresh allowlisted directory, app-local VC libraries and an official fixed WebView2 runtime, writes a relative hash manifest and ZIP. Existing local-use packages and launcher remain untouched.

**Tech Stack:** Tauri 2 / Rust, PyInstaller Python 3.11 / ONNX Runtime, existing React frontend, official Microsoft WebView2 Fixed Version x64, PowerShell/Python packaging and native acceptance tests.

**Approved design:** Prior audit `docs/verification/2026-09-11-portability-audit.md`, explicitly approved by the user's request to produce the self-contained package. Retain writable non-C-drive deployment policy; all work and added components stay on E. No installation into Windows, no modification of original SoundSeeker, personal libraries or startup binding.

## 1. Strict release runtime — completed

Files: `desktop/src-tauri/Cargo.toml`, `src/portable.rs`, `src/state.rs`, `src/lib.rs`, `src/worker.rs`, dedicated runtime module/tests as needed.

- [x] Write failing tests for package-local resolution ignoring `data-location.json` and `SFX_DESK_DATA_ROOT`, required worker/runtime files, and refusal of missing resources without developer fallback.
- [x] Add `portable-distribution = []`; choose explicit fixed browser directory from the executable folder, not system WebView2. Configure environment before app runtime threads to prevent inherited WebView2 user-data/runtime overrides.
- [x] Keep normal local-use behavior unchanged, including C-drive protection. The portable feature does not inspect/import the original application's profile on startup.
- [x] Targeted normal and portable configurations each passed 29 tests; Windows 10 ACL follow-up passed 22 targeted tests and binary-target compilation. Direct EXE startup grants only runtime read/execute permissions on Windows 10, rejecting junctions and resolving System32 using the OS API.

## 2. Frozen worker isolation — completed

Files: `src/sfx_model_kit/audio.py`, dedicated tests in `tests/test_frozen_audio_runtime.py`.

- [x] Write failing tests with a fake frozen `_MEIPASS` tree and poisoned `SFX_FFMPEG`, `PATH`, and `SFX_MODEL_ROOT` values.
- [x] Frozen `resolve_ffmpeg()` uses only sibling packaged `resources/models/tools/ffmpeg/ffmpeg.exe`; missing resources fail closed. Preserve existing development resolution behavior outside frozen mode.
- [x] Run targeted tests plus existing audio/clip tests with E-only basetemp. Initial red 11 failures; green 22 tests, combined 109. Parent integrated 371-test run passed before later packaging safety additions.

## 3. Official runtime and packaging — completed

Files: new `scripts/package-clean-portable.py` and tests; optional separate release build script; `docs/portable-quickstart-zh.md`.

- [x] Download official Fixed Version x64 runtime to E cache, record official URL, SHA-256 and Microsoft Authenticode signature. Extract without installing. Downloaded 153.0.4234.32, Microsoft signature Valid; CAB SHA-256 `2cb653a74426f0aa802c2396775c6bc674fd662d5396bd677f47bfa6e12eba9c`. Windows 10 ACL startup handling is in task 1.
- [x] Verify approved application-local VC runtime binaries from the packaged worker; both Microsoft signatures are valid. Main EXE imports require exactly the two included VC DLLs. All 251 PE files audited: 250 AMD64 plus the official runtime's unused x86 bridge DLL, retained as part of the complete runtime.
- [x] Test packaging guards before implementation: fresh destination only, no personal profile/history/cache, relative manifest paths, exact model allowlist, reject reparse points. Review strengthened inventory provenance and validation of ZIP bytes; actual junction and Unicode ZIP tests added.
- [x] Build worker and portable-feature EXE using existing E toolchains; assemble clean directory without touching accepted local-use package. Strip stale absolute manifest paths and obsolete component inventories, retain license notices and relative provenance.
- [x] Create ZIP plus SHA-256 sidecar and Chinese first-run instructions. 560 files, no data or personal binding; ZIP 1,163,327,508 bytes. Every ZIP member byte hash checked before publication. Native acceptance is tracked below.

## 4. Acceptance and delivery — completed

Files: isolated QA scripts/artifacts, `docs/verification/2026-09-11-clean-portable.md`.

- [x] Extract ZIP into a fresh path outside the source tree containing Chinese and spaces. Poison developer env and source profile bindings, restrict child PATH, verify loaded components come from the copied package. Retain the real Windows account environment while isolating all application/WebView data; this is not a new Windows user test.
- [x] Verify empty profile, add synthetic WAV/MP3 with metadata, confirm metadata, vectors, UCS, semantic search, waveform/selection playback and export. No user audio is read or changed. Final scan writes vectors 2/2 and UCS 2/2 with no failures.
- [x] Verify startup again and after moving the test package; keep audio fixtures in their independently existing location. Fix and regression-test managed vector paths and stale region-cache receipts. Both native launches pass with no owned processes left behind.
- [x] Run relevant regression suites, validate archive file hashes, verify delivered tree still has no data directory. Final Python 433 and frontend 1346 pass. Document Windows 10 Pro 22H2 x64 and distinguish same-host isolation from another physical computer/clean OS VM. Final report: `E:\zhaoshangqi\AI\sfx-clean-portable-qa-20260911-1b0045e5567a\report.json`, `passed=true`; delivery ZIP SHA-256 `3ab8a25082d6bf599a6421e8f199fe909125000286f0be3586c126b1cb96d121`.

No promise of universal OS/device compatibility or untested physical-device behavior. Ship only actual artifacts that pass the available acceptance gates; record any outstanding verification boundary clearly.

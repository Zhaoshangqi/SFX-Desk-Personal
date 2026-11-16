# SFX Desk Personal Standalone Phase 1 Implementation Plan

> **For agentic workers:** Execute task-by-task with tests first. Do not initialize Git, create commits, or add any REAPER/DAW bridge unless the user changes scope explicitly.

**Goal:** Deliver a genuinely usable Windows x64 portable desktop application that scans a local SFX library, builds its own metadata/CLAP/UCS indexes, supports keyword/semantic/audio/hybrid search, previews waveforms and audio, and lets users drag, copy, or safely export files without depending on SoundSeeker, REAPER, or any other DAW.

**Architecture:** SoundSeeker remains the product/workflow reference. Tauri 2 hosts a React/TypeScript UI and Rust local core. The verified `sfx_model_kit` runs as a supervised local NDJSON worker. SQLite FTS5 stores metadata search; versioned float32 files provide exact mmap CLAP retrieval. ReaperAI contributes only host-independent ideas for durable tasks, cancellation, preview ownership, bounded decoding, generation fencing, and tests.

**Toolchain Boundary:** Every newly installed toolchain, package cache, temporary file, and build output must live under `E:\zhaoshangqi\AI\soundseeker-model-kit`. Use project-local `RUSTUP_HOME`, `CARGO_HOME`, npm cache, pip cache, `TEMP`, and `TMP`; run rustup with `--no-modify-path`. Do not install new development components to C:.

**Phase 1 Exclusions:** No REAPER Bridge, ReaScript, DAW plugin, PANNs, Milvus, Docker, Flask, online LLM, ElevenLabs, account, marketplace, telemetry, auto-update, effects editor, layering editor, renaming, favorites, or playlists. Hide unimplemented features instead of displaying placeholders.

---

## Task 0: Create And Verify The E-Drive-Only Development Environment

**Files:**
- Create: `scripts/dev-env.ps1`
- Create: `scripts/install-rust-e-drive.ps1`
- Create: `scripts/verify-dev-env.ps1`
- Modify: `.gitignore`

- [ ] Create project-local directories `.toolchains/rustup`, `.toolchains/cargo`, `.cache/npm`, `.cache/pip`, `.cache/temp`, and `.cache/rust-download`.
- [ ] Implement `dev-env.ps1` so dot-sourcing it sets `RUSTUP_HOME`, `CARGO_HOME`, `NPM_CONFIG_CACHE`, `PIP_CACHE_DIR`, `TEMP`, `TMP`, `CARGO_TARGET_DIR`, and prepends `.toolchains/cargo/bin` to `PATH`.
- [ ] Make every path executable-relative to the project root; reject any configured cache or toolchain path whose resolved drive is not `E:`.
- [ ] Download official `rustup-init.exe` into `.cache/rust-download` and install minimal stable `x86_64-pc-windows-msvc` with `--no-modify-path`.
- [ ] Verify `rustc`, `cargo`, and `rustup` resolve from `.toolchains`, and record their versions without changing machine-wide environment variables.
- [ ] Add generated toolchains, caches, Rust targets, Python builds, Node modules, and portable output to `.gitignore`.

## Task 1: Scaffold The Testable Standalone Tauri Shell

**Files:**
- Create: `desktop/package.json`
- Create: `desktop/package-lock.json`
- Create: `desktop/index.html`
- Create: `desktop/tsconfig.json`
- Create: `desktop/vite.config.ts`
- Create: `desktop/src/main.tsx`
- Create: `desktop/src/App.tsx`
- Create: `desktop/src/App.test.tsx`
- Create: `desktop/src/test/setup.ts`
- Create: `desktop/src/styles/tokens.css`
- Create: `desktop/src/styles/app.css`
- Create: `desktop/src-tauri/Cargo.toml`
- Create: `desktop/src-tauri/build.rs`
- Create: `desktop/src-tauri/tauri.conf.json`
- Create: `desktop/src-tauri/capabilities/default.json`
- Create: `desktop/src-tauri/src/main.rs`
- Create: `desktop/src-tauri/src/lib.rs`

- [ ] Write a failing UI test requiring the search box, library action, index status, result workspace, detail panel, and bottom player.
- [ ] Install all npm packages locally under `desktop/node_modules` while npm cache and temp remain on E:.
- [ ] Add Rust/Tauri dependencies while `CARGO_HOME` and `CARGO_TARGET_DIR` remain on E:.
- [ ] Implement the cold-black/mint-green standalone shell without any REAPER labels, controls, or unavailable feature placeholders.
- [ ] Configure strict TypeScript, Vitest/jsdom, Vite, least-privilege Tauri capabilities, and a Windows portable-oriented bundle identifier.
- [ ] Run frontend tests, typecheck, Vite build, `cargo check`, `cargo test`, and verify all generated paths stay on E:.

## Task 2: Add Portable Paths, Diagnostics, And The Initial Database

**Files:**
- Create: `desktop/src-tauri/src/error.rs`
- Create: `desktop/src-tauri/src/portable.rs`
- Create: `desktop/src-tauri/src/diagnostics.rs`
- Create: `desktop/src-tauri/src/db/mod.rs`
- Create: `desktop/src-tauri/src/db/migrations/0001_initial.sql`
- Create: `desktop/src-tauri/tests/portable_paths.rs`
- Create: `desktop/src-tauri/tests/database_migration.rs`

- [ ] Write failing tests for executable-relative resources, configurable data roots, path traversal rejection, and an idempotent SQLite migration.
- [ ] Resolve `resources`, `data`, caches, indexes, logs, and exports from the executable directory or an explicit validated E:/user-selected data root.
- [ ] Create tables for libraries, audio files, FTS5, ingest tasks/items, component state, vector generations, scan failures, settings, preview cache, and export jobs.
- [ ] Enable foreign keys, WAL, busy timeout, migration transactions, and stable public error codes without exposing absolute paths in generic UI messages.
- [ ] Add a diagnostic command for model identity, FFmpeg, worker, database, writable data path, and free-space checks.
- [ ] Run focused Rust tests with temporary directories located under the project E-drive temp root.

## Task 3: Implement The Versioned Python NDJSON Worker

**Files:**
- Create: `src/sfx_model_kit/protocol.py`
- Create: `src/sfx_model_kit/worker.py`
- Modify: `src/sfx_model_kit/audio.py`
- Modify: `src/sfx_model_kit/runtime.py`
- Modify: `src/sfx_model_kit/ucs.py`
- Modify: `pyproject.toml`
- Create: `tests/test_protocol.py`
- Create: `tests/test_worker.py`
- Modify: `tests/test_runtime.py`

- [ ] Write failing tests for strict request validation, one-response-per-line output, progress events, cancellation, malformed input, path boundaries, and deterministic model metadata.
- [ ] Support `health`, `model_info`, `embed_text`, `embed_audio`, `embed_audio_batch`, `classify_ucs`, `match_ucs_prototypes`, `translate_zh_en`, and `cancel`.
- [ ] Remove production fallback to any `D:\soundseeker` source path; all runtime artifacts must resolve from this project or the portable resources directory.
- [ ] Preserve the verified `clap-lora-v3` preprocessing contract and 512-dimensional normalized space; version any long-file sampling change separately.
- [ ] Keep logs on stderr and emit UTF-8 NDJSON only on stdout, flushing every event and terminal response.
- [ ] Install Python test/build extras into the existing E-drive `.venv` with pip cache/temp on E:, then run all Python tests.

## Task 4: Supervise The Worker From Rust

**Files:**
- Create: `desktop/src-tauri/src/worker/protocol.rs`
- Create: `desktop/src-tauri/src/worker/mod.rs`
- Create: `desktop/src-tauri/tests/worker_protocol.rs`
- Create: `desktop/src-tauri/tests/worker_supervision.rs`

- [ ] Write failing round-trip tests against a deterministic fake worker.
- [ ] Own exactly one worker process, one stdin writer, one stdout reader, and one pending-request map.
- [ ] Validate protocol version, request IDs, method result shape, model hashes, embedding space, dimensions, and preprocessing version.
- [ ] Implement cancellation, timeout, stderr log capture, at-most-three restart policy, and no unsafe replay after a crash.
- [ ] Use the project Python worker in development and the packaged worker executable in portable builds.
- [ ] Run Rust protocol and supervision tests.

## Task 5: Register Libraries And Build A Durable Metadata Queue

**Files:**
- Create: `desktop/src-tauri/src/library/mod.rs`
- Create: `desktop/src-tauri/src/library/scanner.rs`
- Create: `desktop/src-tauri/src/library/metadata.rs`
- Create: `desktop/src-tauri/tests/library_scan.rs`

- [ ] Write failing tests for add-library validation, duplicate roots, bounded enumeration, pause/resume/cancel, restart recovery, moved/offline roots, and source-file immutability.
- [ ] Register only explicit user-selected roots and never scan the whole machine automatically.
- [ ] Enumerate supported audio extensions into persisted tasks with stable file identity, bounded transactions, and visible per-file failures.
- [ ] Extract filename/path, size, mtime, duration, sample rate, channels, format, and available BWF/iXML/RIFF metadata before AI analysis.
- [ ] Commit searchable metadata early so keyword search and preview become usable while CLAP/UCS work continues.
- [ ] Run scan tests and verify source hashes/timestamps are unchanged.

## Task 6: Build And Atomically Activate CLAP/UCS Generations

**Files:**
- Create: `desktop/src-tauri/src/index/mod.rs`
- Create: `desktop/src-tauri/src/index/vector_file.rs`
- Create: `desktop/src-tauri/tests/vector_generation.rs`

- [ ] Write failing tests for partial append recovery, stale lease reclaim, cancellation, corrupt matrix rejection, mismatched IDs, wrong dimensions, wrong embedding space, and failed activation.
- [ ] Store CLAP vectors as contiguous normalized `float32[N,512]` files plus ID map and manifest under per-library generation directories.
- [ ] Persist independent component states for metadata, waveform, CLAP, UCS classifier, and UCS prototypes.
- [ ] Analyze bounded batches through the worker, prioritizing foreground queries over new background batches.
- [ ] Validate row counts, IDs, dimensions, hashes, and model contract before atomically switching the active generation.
- [ ] Run generation recovery tests.

## Task 6A: Import The Completed SoundSeeker Generation Once

**Files:**
- Create: `desktop/src-tauri/src/soundseeker.rs`
- Create: `desktop/src-tauri/src/soundseeker_import.rs`
- Create: `desktop/src-tauri/tests/soundseeker_index.rs`
- Create: `desktop/src-tauri/tests/soundseeker_import.rs`
- Modify: `desktop/src-tauri/src/commands.rs`
- Modify: `desktop/src-tauri/src/lib.rs`
- Modify: `desktop/src/contracts.ts`
- Modify: `desktop/src/lib/backend.ts`
- Modify: `desktop/src/App.tsx`

- [x] Write failing tests for metadata-only detection, vector file size, ID row alignment, and incompatible embedding spaces.
- [x] Auto-detect the configured index root from SoundSeeker's read-only `index_location.json` and inspect library `meta.json` without opening an active database.
- [x] Display the detected libraries and clearly distinguish metadata availability from completed CLAP vector availability.
- [ ] After SoundSeeker finishes and stops writing, create a consistent read-only snapshot into the personal app's E-drive data root; never share write ownership.
- [ ] Validate the active generation manifest, `clap-lora-v3`, encoder version, dimension 512, model hashes, vector byte length, row count, and ordered IDs before activation.
- [ ] Import reusable metadata and UCS fields; when UCS fields are absent but CLAP vectors are valid, classify those vectors without decoding the source audio again.
- [ ] Record path aliases for mapped-drive-to-UNC or user-selected root remapping and mark unavailable source roots offline instead of deleting records.
- [ ] Run the imported 157k library through keyword, semantic, UCS, preview, restart, and source-immutability acceptance before switching future additions to the personal scanner.

## Task 7: Implement Keyword, Semantic, Audio, And Hybrid Search

**Files:**
- Create: `desktop/src-tauri/src/search/mod.rs`
- Create: `desktop/src-tauri/src/search/query.rs`
- Create: `desktop/src-tauri/src/search/fts.rs`
- Create: `desktop/src-tauri/src/search/vector.rs`
- Create: `desktop/src-tauri/src/search/fusion.rs`
- Create: `desktop/src-tauri/tests/search.rs`

- [ ] Write failing tests for bounded query parsing, phrase/include/exclude/AND/OR, FTS ranking, cosine ranking, same-file exclusion, filters, pagination, deterministic RRF, and degraded semantic mode.
- [ ] Retrieve keyword candidates with SQLite FTS5/BM25 and exact semantic/audio candidates with read-only mmap cosine search.
- [ ] Use local Chinese metadata matching plus verified local translation when available; never silently pretend Chinese semantic translation succeeded.
- [ ] Fuse keyword and semantic ranks with deterministic RRF and return per-component score explanations.
- [ ] Cancel stale searches by request ID and keep active generation handles valid while a new generation activates.
- [ ] Run search tests and a synthetic 160k-vector latency benchmark, recording measured rather than claimed performance.

## Task 8: Add Read-Only Waveform And Audio Preview

**Files:**
- Create: `desktop/src-tauri/src/preview.rs`
- Create: `desktop/src-tauri/tests/preview.rs`
- Create: `desktop/src/components/PlayerBar.tsx`
- Create: `desktop/src/components/PlayerBar.test.tsx`

- [ ] Write failing tests for fixed-size waveform peaks, proxy cache keys, source immutability, rapid selection changes, stop-before-delete, and cleanup of app-owned files only.
- [ ] Generate waveform peaks and optional FFmpeg preview proxies under the app cache without modifying source audio.
- [ ] Enforce one preview owner with explicit loading, playing, paused, stopped, unavailable, and error states.
- [ ] Implement play/pause/stop, seek, volume, duration, current time, and visible waveform state in the bottom player.
- [ ] Keep decoding/playback failures isolated to the selected file and leave search responsive.
- [ ] Run Rust and frontend preview tests.

## Task 9: Expose Typed Commands And Build The Search Workspace

**Files:**
- Create: `desktop/src/contracts.ts`
- Create: `desktop/src/lib/backend.ts`
- Create: `desktop/src/state/useAppStore.ts`
- Create: `desktop/src/components/AppShell.tsx`
- Create: `desktop/src/components/SearchBar.tsx`
- Create: `desktop/src/components/ResultTable.tsx`
- Create: `desktop/src/components/DetailPanel.tsx`
- Create: `desktop/src/components/LibraryDialog.tsx`
- Modify: `desktop/src/App.tsx`
- Modify: `desktop/src-tauri/src/lib.rs`

- [ ] Write failing UI tests for mode switching, stale-response rejection, selection, keyboard movement, scan progress, degraded-mode banners, and error recovery.
- [ ] Expose typed commands for app status, libraries, scan control, search, details, waveform/preview, drag preparation, export, and diagnostics.
- [ ] Build the SoundSeeker-first workspace: query/mode controls, library/UCS filters, virtualized results, coverage/progress, right detail panel, and persistent player.
- [ ] Keep all filesystem/database access behind Rust commands and all AI access behind the supervised worker.
- [ ] Hide later-phase navigation and controls completely.
- [ ] Run UI tests, typecheck, production frontend build, and Rust command-contract tests.

## Task 10: Add Standalone Drag, Copy, Open, And Safe Export

**Files:**
- Create: `desktop/src-tauri/src/delivery.rs`
- Create: `desktop/src-tauri/tests/delivery.rs`
- Create: `desktop/src/components/DeliveryMenu.tsx`
- Create: `desktop/src/components/DeliveryMenu.test.tsx`

- [ ] Write failing tests for missing files, multi-selection order, direct-source drag, temporary-output ownership, output collisions, path traversal, partial copy failure, and cleanup.
- [ ] Support copy path, open containing folder, copy selected files, native file drag, and export to a user-selected directory.
- [ ] Pass source paths directly only for unprocessed assets; materialize processed data into app-owned temporary/export files first.
- [ ] Use temporary-file-plus-atomic-rename for exports and never silently overwrite an existing destination.
- [ ] Persist export job results without storing external application private state.
- [ ] Verify drag/export with Explorer and at least one generic file-drop target; no DAW is required.

## Task 11: Build And Verify The Portable Directory

**Files:**
- Create: `scripts/worker_entry.py`
- Create: `scripts/build_portable.ps1`
- Create: `scripts/verify_portable.ps1`
- Create: `tests/fixtures/audio/fixture-manifest.json`
- Create: `docs/verification/phase-1-report.md`
- Modify: `README.md`

- [ ] Build deterministic short WAV fixtures plus one corrupt file and record source hashes.
- [ ] Package the Python worker with PyInstaller `--onedir` so target machines do not require Python.
- [ ] Assemble `SFXDeskPersonal/` with `SFXDesk.exe`, models, Python runtime, FFmpeg, empty data directories, licenses, and README; exclude development caches/toolchains and all SoundSeeker/ReaperAI runtime data.
- [ ] Fail packaging when a model hash, worker, FFmpeg binary, embedding contract, or license inventory is missing.
- [ ] Copy the portable directory to another E-drive path and run it with no development checkout, no SoundSeeker, no REAPER, and an empty data directory.
- [ ] Record build hashes, commands, test counts, scan/search latency, fixture results, source-file hashes, drag/export evidence, and remaining listening/visual acceptance gaps.

## Task 12: Complete The Standalone Vertical-Slice Acceptance

- [ ] Run Python, frontend, Rust, formatting, lint, build, and portable verification suites with all caches and temp directories on E:.
- [ ] Add the fixture library from an empty database and confirm metadata results appear before background CLAP/UCS completion.
- [ ] Verify keyword, English semantic, Chinese metadata/translated semantic when available, reference-audio, and hybrid search with visible score explanations.
- [ ] Preview waveform/audio, restart the app, and confirm libraries, task progress, active generation, and search recover correctly.
- [ ] Drag one and multiple source files, export selected files, test a collision, and verify source hashes/timestamps remain unchanged.
- [ ] Launch the copied portable build independently and report automated, structural, runtime, listening, and visual acceptance separately.

## Self-Review Checklist

- [ ] The product runs completely without SoundSeeker, REAPER, or any DAW.
- [ ] SoundSeeker remains the product reference; ReaperAI contributes only host-independent safety patterns.
- [ ] No new toolchain, cache, temp directory, or project dependency is installed to C:.
- [ ] Metadata search is usable before background CLAP/UCS indexing finishes.
- [ ] Every source audio operation is read-only and every app-owned output path is validated.
- [ ] `clap-lora-v3`, 512 dimensions, preprocessing version, and model hashes are verified at every vector boundary.
- [ ] A failed index generation cannot replace a valid active generation.
- [ ] Worker requests have IDs, cancellation/timeout behavior, and no unsafe automatic replay.
- [ ] Drag/export never silently overwrites and never requires an external host.
- [ ] Automated, structural, runtime, listening, and visual evidence are reported separately.

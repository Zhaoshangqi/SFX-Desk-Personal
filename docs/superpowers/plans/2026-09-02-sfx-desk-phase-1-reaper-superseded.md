# SFX Desk Personal Phase 1 Implementation Plan (Superseded)

> Superseded on 2026-09-02 after the user confirmed that the personal edition must be a completely standalone desktop application. This historical plan must not be implemented because it includes a REAPER bridge and REAPER acceptance path.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the first genuinely usable Windows x64 portable build that scans a real local SFX library, builds its own metadata/CLAP/UCS index, performs keyword/semantic/hybrid search, previews results, and sends one or more files to the active REAPER project.

**Architecture:** SoundSeeker remains the product and workflow reference. A Tauri 2 desktop app owns the UI and a Rust local core; the existing `sfx_model_kit` runs as a supervised NDJSON worker; a minimal REAPER Lua bridge performs only versioned, validated project operations. ReaperAI contributes selected transaction, cancellation, preview-cleanup, generation-fencing, and test patterns, but its Flask/Milvus/PANNs/online-provider stack is not restored.

**Tech Stack:** Tauri 2, React, TypeScript, Vite, Vitest, Rust stable MSVC, rusqlite/SQLite FTS5, memmap2, Python 3.11, ONNX Runtime, NumPy, SoundFile, FFmpeg, REAPER ReaScript Lua.

---

## Scope And Source Priority

Implementation conflicts are resolved in this order:

1. `docs/superpowers/specs/2026-09-02-sfx-desk-personal-design.md`.
2. The verified `src/sfx_model_kit/` model contracts and `clap-lora-v3` embedding space.
3. Audited SoundSeeker behavior and local database structure.
4. Selected ReaperAI safety and recovery patterns.

Phase 1 includes only the first usable vertical slice. Favorites, playlists, renaming, full effects, layering editor, rendering, and expanded REAPER workflows remain in later phase-specific plans. Hidden unfinished features are preferable to visible placeholders.

The workspace is not currently a Git repository, so this plan intentionally uses test checkpoints rather than commit steps. Do not initialize Git or create commits unless the user explicitly asks.

## File Map

### Existing Python Model Kit

- Modify `src/sfx_model_kit/audio.py`: bounded decoding, representative windows, waveform peaks, and removal of production fallback to `D:\soundseeker`.
- Modify `src/sfx_model_kit/runtime.py`: batch audio analysis and model metadata.
- Modify `src/sfx_model_kit/ucs.py`: serializable UCS classifier/prototype results.
- Create `src/sfx_model_kit/protocol.py`: strict NDJSON request, event, result, error, and cancellation contracts.
- Create `src/sfx_model_kit/worker.py`: long-running stdin/stdout worker.
- Create `tests/test_protocol.py`: protocol validation tests.
- Create `tests/test_worker.py`: worker lifecycle, batching, cancellation, and path-boundary tests.
- Modify `tests/test_runtime.py`: preprocessing and batch regression tests.

### Desktop Frontend

- Create `desktop/package.json`: frontend, Tauri CLI, and test commands.
- Create `desktop/package-lock.json`: generated dependency lockfile.
- Create `desktop/index.html`: Vite entry document.
- Create `desktop/tsconfig.json`: strict TypeScript configuration.
- Create `desktop/vite.config.ts`: Vite and Vitest configuration.
- Create `desktop/src/main.tsx`: React bootstrap.
- Create `desktop/src/App.tsx`: application shell and route composition.
- Create `desktop/src/test/setup.ts`: Vitest DOM matchers and cleanup.
- Create `desktop/src/contracts.ts`: versioned frontend command/event DTOs.
- Create `desktop/src/lib/backend.ts`: typed Tauri invoke/event adapter.
- Create `desktop/src/state/useAppStore.ts`: search, selection, player, index task, and bridge state.
- Create `desktop/src/components/AppShell.tsx`: navigation, search center, details, and player regions.
- Create `desktop/src/components/SearchBar.tsx`: query and mode controls.
- Create `desktop/src/components/ResultTable.tsx`: virtualized result table and selection.
- Create `desktop/src/components/DetailPanel.tsx`: metadata, UCS, and score explanation.
- Create `desktop/src/components/PlayerBar.tsx`: preview transport and waveform display.
- Create `desktop/src/components/LibraryDialog.tsx`: library registration and scan controls.
- Create `desktop/src/components/ReaperSendDialog.tsx`: destination confirmation and insert mode.
- Create `desktop/src/styles/tokens.css`: cold-black and mint-green design tokens.
- Create `desktop/src/styles/app.css`: responsive shell and component layout.
- Create `desktop/src/**/*.test.tsx`: frontend behavior tests adjacent to components.

### Rust/Tauri Core

- Create `desktop/src-tauri/Cargo.toml`: Rust dependencies and binary metadata.
- Create `desktop/src-tauri/tauri.conf.json`: portable app, permissions, resources, and bundle configuration.
- Create `desktop/src-tauri/capabilities/default.json`: least-privilege Tauri capabilities.
- Create `desktop/src-tauri/src/main.rs`: desktop entry point.
- Create `desktop/src-tauri/src/lib.rs`: managed state, commands, and event wiring.
- Create `desktop/src-tauri/src/error.rs`: public error codes and private diagnostics.
- Create `desktop/src-tauri/src/portable.rs`: executable-relative resource/data resolution.
- Create `desktop/src-tauri/src/db/mod.rs`: connection factory and migrations.
- Create `desktop/src-tauri/src/db/migrations/0001_initial.sql`: Phase 1 schema and FTS triggers.
- Create `desktop/src-tauri/src/library/mod.rs`: library registration/query API.
- Create `desktop/src-tauri/src/library/scanner.rs`: bounded enumeration and durable scan queue.
- Create `desktop/src-tauri/src/library/metadata.rs`: file metadata and FFmpeg probe adapter.
- Create `desktop/src-tauri/src/index/mod.rs`: generation lifecycle and component states.
- Create `desktop/src-tauri/src/index/vector_file.rs`: append, recovery, validation, mmap, and atomic activation.
- Create `desktop/src-tauri/src/worker/mod.rs`: Python process supervision and request routing.
- Create `desktop/src-tauri/src/worker/protocol.rs`: Rust mirror of NDJSON contracts.
- Create `desktop/src-tauri/src/search/mod.rs`: search orchestration.
- Create `desktop/src-tauri/src/search/query.rs`: mode and bounded query parsing.
- Create `desktop/src-tauri/src/search/fts.rs`: FTS5/BM25 retrieval.
- Create `desktop/src-tauri/src/search/vector.rs`: exact normalized cosine retrieval.
- Create `desktop/src-tauri/src/search/fusion.rs`: deterministic RRF and score explanations.
- Create `desktop/src-tauri/src/preview.rs`: FFmpeg preview proxy lifecycle.
- Create `desktop/src-tauri/src/reaper/mod.rs`: bridge discovery, handshake, request, timeout, and response validation.
- Create `desktop/src-tauri/src/reaper/protocol.rs`: versioned REAPER bridge contracts.
- Create `desktop/src-tauri/tests/*.rs`: migration, scanner, vector, search, worker, and bridge contract tests.

### REAPER Bridge

- Create `resources/reaper-bridge/SFXDesk_Bridge.lua`: one persistent defer loop and Action entry point.
- Create `resources/reaper-bridge/sfxdesk/json.lua`: reviewed MIT JSON module derived from ReaperAI with attribution.
- Create `resources/reaper-bridge/sfxdesk/protocol.lua`: path-safe request/response and protocol validation.
- Create `resources/reaper-bridge/sfxdesk/project.lua`: live project identity and cursor information.
- Create `resources/reaper-bridge/sfxdesk/import.lua`: single/multiple file transaction import.
- Create `resources/reaper-bridge/tests/run.lua`: fake-API unit harness.
- Create `resources/reaper-bridge/tests/test_protocol.lua`: malformed and duplicate request rejection.
- Create `resources/reaper-bridge/tests/test_import.lua`: Undo, rollback, and GUID receipt tests.

## Task 0: Verify And Authorize The Build Toolchain

**Files:**
- Modify: none

- [ ] **Step 1: Recheck installed prerequisites without changing the machine**

Run:

```powershell
where.exe node
where.exe npm.cmd
where.exe python
where.exe rustc
where.exe cargo
& "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
```

Expected: Node, npm, Python, and Visual C++ are found. The current audited machine reports no `rustc` or `cargo`.

- [ ] **Step 2: Obtain explicit user authorization before installation**

Explain that Tauri development requires Rust stable MSVC and project-local npm/Cargo dependencies. Do not run installation, upgrade, or machine configuration commands until the user explicitly approves them.

- [ ] **Step 3: Install only the approved Rust prerequisite**

After approval, run:

```powershell
winget install --id Rustlang.Rustup --exact --accept-package-agreements --accept-source-agreements
```

Expected: Rustup installs successfully. Do not install unrelated workloads.

- [ ] **Step 4: Select and verify the Windows MSVC toolchain**

Open a fresh shell, then run:

```powershell
rustup default stable-msvc
rustup target add x86_64-pc-windows-msvc
rustc --version
cargo --version
```

Expected: all commands exit `0`; the host/target is `x86_64-pc-windows-msvc`.

## Task 1: Scaffold The Tauri/React Testable Shell

**Files:**
- Create: `desktop/package.json`
- Create: `desktop/index.html`
- Create: `desktop/tsconfig.json`
- Create: `desktop/vite.config.ts`
- Create: `desktop/src/main.tsx`
- Create: `desktop/src/App.tsx`
- Create: `desktop/src/test/setup.ts`
- Create: `desktop/src/styles/tokens.css`
- Create: `desktop/src/styles/app.css`
- Create: `desktop/src-tauri/Cargo.toml`
- Create: `desktop/src-tauri/tauri.conf.json`
- Create: `desktop/src-tauri/capabilities/default.json`
- Create: `desktop/src-tauri/src/main.rs`
- Create: `desktop/src-tauri/src/lib.rs`
- Test: `desktop/src/App.test.tsx`

- [ ] **Step 1: Write a failing shell test**

```tsx
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("SFX Desk shell", () => {
  it("exposes the SoundSeeker-first search workspace", () => {
    render(<App />);
    expect(screen.getByRole("searchbox", { name: "搜索音效" })).toBeVisible();
    expect(screen.getByText("素材库")).toBeVisible();
    expect(screen.getByText("REAPER")).toBeVisible();
  });
});
```

- [ ] **Step 2: Create the package manifest and install project-local dependencies**

After Task 0 authorization, define scripts `dev`, `build`, `test`, `test:run`, `typecheck`, `tauri`, and install:

```powershell
Set-Location desktop
npm.cmd install react react-dom zustand @tanstack/react-virtual @tauri-apps/api
npm.cmd install @tauri-apps/plugin-dialog
npm.cmd install --save-dev typescript vite @vitejs/plugin-react vitest jsdom @testing-library/react @testing-library/jest-dom @testing-library/user-event @types/react @types/react-dom @tauri-apps/cli
Set-Location src-tauri
cargo add tauri@2
cargo add serde --features derive
cargo add serde_json thiserror anyhow memmap2 sha2 hex walkdir parking_lot crossbeam-channel rayon chrono
cargo add uuid --features v4,serde
cargo add rusqlite --features bundled
cargo add tauri-plugin-dialog@2
cargo add --dev tempfile
```

Expected: `desktop/package-lock.json` and `desktop/src-tauri/Cargo.lock` are created and `npm.cmd audit` does not report an unreviewed critical production vulnerability. Configure Vitest to load `src/test/setup.ts` and ignore `src-tauri` in the Vite watcher.

- [ ] **Step 3: Implement the minimal cold-black/mint shell**

Use these initial tokens in `desktop/src/styles/tokens.css`:

```css
:root {
  color-scheme: dark;
  --bg-0: #080c0d;
  --bg-1: #0d1314;
  --bg-2: #131b1c;
  --line: #243132;
  --text-1: #edf7f4;
  --text-2: #91a5a1;
  --mint: #63f5c5;
  --mint-soft: #183e34;
  --danger: #ff6b78;
  --radius: 8px;
}
```

The first `App` contains a left navigation rail, a center search/result region, a right detail region, and a bottom player region. Do not add Phase 2-5 placeholder controls.

- [ ] **Step 4: Configure the minimal Tauri application**

Use identifier `com.zhaoshangqi.sfxdesk.personal`, product name `SFX Desk Personal`, a minimum window size of `1180x720`, and Vite build output `../dist`. Enable only the capabilities needed for core invoke/event APIs; do not grant blanket shell or filesystem access to frontend JavaScript.

- [ ] **Step 5: Run the frontend and Rust shell checks**

```powershell
Set-Location desktop
npm.cmd run test:run
npm.cmd run typecheck
npm.cmd run build
Set-Location src-tauri
cargo check
```

Expected: the shell test passes, TypeScript has no errors, Vite builds, and `cargo check` exits `0`.

## Task 2: Add Portable Paths, Errors, And The Initial Database

**Files:**
- Create: `desktop/src-tauri/src/error.rs`
- Create: `desktop/src-tauri/src/portable.rs`
- Create: `desktop/src-tauri/src/db/mod.rs`
- Create: `desktop/src-tauri/src/db/migrations/0001_initial.sql`
- Modify: `desktop/src-tauri/src/lib.rs`
- Test: `desktop/src-tauri/tests/portable_paths.rs`
- Test: `desktop/src-tauri/tests/migrations.rs`

- [ ] **Step 1: Write failing portable-path tests**

```rust
#[test]
fn portable_layout_never_uses_soundseeker_paths() {
    let root = tempfile::tempdir().unwrap();
    let layout = PortableLayout::from_executable_dir(root.path()).unwrap();
    assert_eq!(layout.data_dir, root.path().join("data"));
    assert_eq!(layout.models_dir, root.path().join("resources/models"));
    assert!(!layout.models_dir.to_string_lossy().contains("D:\\soundseeker"));
}
```

Also test an explicit external data directory, canonicalized cache/source non-overlap, and rejection of a data path that equals a registered source-library root.

- [ ] **Step 2: Define stable public errors**

```rust
#[derive(Debug, serde::Serialize)]
pub struct PublicError {
    pub code: &'static str,
    pub message: String,
    pub retryable: bool,
}
```

Use fixed codes such as `invalid_path`, `database_unavailable`, `worker_unavailable`, `index_incompatible`, `reaper_unavailable`, and `operation_failed`. Keep absolute-path diagnostics in local logs, not in generic UI messages.

- [ ] **Step 3: Write a failing migration test**

The test opens a temporary database, runs migrations twice, and verifies these Phase 1 tables:

```text
schema_migrations
libraries
audio_files
audio_files_fts
ingest_tasks
ingest_items
vector_generations
component_state
scan_failures
app_settings
reaper_transfers
```

It must also verify `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout>=5000`, and idempotent migration application.

- [ ] **Step 4: Implement the schema with generation fencing**

`component_state` contains `audio_file_id`, `component`, `state`, `version`, `claim_generation`, `claimed_at`, `lease_deadline`, and `last_error_code`. Allowed components in Phase 1 are `metadata`, `waveform`, `clap`, `ucs_classifier`, and `ucs_prototype`; allowed states are `pending`, `indexing`, `indexed`, and `failed`.

`vector_generations` contains `id`, `library_id`, `embedding_space_id`, `dimension`, `state`, `row_count`, `matrix_path`, `ids_path`, `created_at`, and `activated_at`. Only a fully validated `ready` generation may become `active`.

- [ ] **Step 5: Run focused Rust tests**

```powershell
cargo test --test portable_paths --test migrations
```

Expected: all tests pass and no files are written outside temporary directories.

## Task 3: Implement The Versioned Python NDJSON Worker

**Files:**
- Create: `src/sfx_model_kit/protocol.py`
- Create: `src/sfx_model_kit/worker.py`
- Modify: `src/sfx_model_kit/runtime.py`
- Modify: `src/sfx_model_kit/ucs.py`
- Modify: `pyproject.toml`
- Test: `tests/test_protocol.py`
- Test: `tests/test_worker.py`

- [ ] **Step 1: Write failing protocol tests**

```python
def test_request_requires_exact_protocol_and_bounded_id():
    request = parse_request({
        "protocol": 1,
        "id": "req-001",
        "method": "health",
        "params": {},
    })
    assert request.id == "req-001"
    with pytest.raises(ProtocolError):
        parse_request({"protocol": 2, "id": "../escape", "method": "health", "params": {}})
```

Cover duplicate JSON keys, NaN/Infinity, overlong IDs, unknown methods, traversal, paths outside authorized roots, requests over 1 MiB, and batch sizes over 32.

- [ ] **Step 2: Define the exact worker methods**

```text
health
model_info
embed_text
analyze_audio_batch
waveform_peaks
cancel
shutdown
```

`analyze_audio_batch` returns, per file, one normalized 512-float embedding, duration/sample-rate/channel metadata, UCS classifier top 5, UCS prototype top 5, and a bounded failure object. The response includes `embedding_space_id="clap-lora-v3"` and `preprocess_version`.

- [ ] **Step 3: Implement line-safe responses and progress events**

```json
{"protocol":1,"id":"req-001","event":"progress","data":{"completed":3,"total":10}}
{"protocol":1,"id":"req-001","result":{"ok":true}}
{"protocol":1,"id":"req-001","error":{"code":"audio_decode_failed","message":"Audio could not be decoded","retryable":false}}
```

Configure `sys.stdin` and `sys.stdout` as UTF-8 with replacement on malformed diagnostics. Write exactly one JSON object per line and flush after every event/result. Never write logs to stdout.

- [ ] **Step 4: Add a console entry point**

Extend `[project.scripts]` and replace the existing `[project.optional-dependencies]` block; do not add a duplicate TOML table:

```toml
[project.scripts]
sfx-model-kit = "sfx_model_kit.cli:main"
sfx-model-worker = "sfx_model_kit.worker:main"

[project.optional-dependencies]
inspect = ["onnx>=1.16", "safetensors>=0.4"]
test = ["pytest>=8"]
build = ["pyinstaller>=6"]
```

After installation authorization, install the editable test/build extras into the existing project environment with `& .\.venv\Scripts\python.exe -m pip install -e ".[test,build]"`.

- [ ] **Step 5: Run Python tests**

```powershell
& .\.venv\Scripts\python.exe -m pytest tests\test_protocol.py tests\test_worker.py tests\test_runtime.py -q
```

Expected: all tests pass; cancellation yields one terminal result; no request can read outside authorized roots.

## Task 4: Harden Audio Decoding And Long-File Sampling

**Files:**
- Modify: `src/sfx_model_kit/audio.py`
- Modify: `src/sfx_model_kit/runtime.py`
- Test: `tests/test_audio.py`

- [ ] **Step 1: Write failing decoding and representative-window tests**

Test a short mono WAV, stereo WAV, corrupt file, FFmpeg fallback, a synthetic 120-second file, and a synthetic 600-second file. The 120-second file preserves the already verified sliding-window aggregation; only the 600-second file crosses the explicit long-audio threshold and selects deterministic 10-second windows centered near 10%, 50%, and 90%.

- [ ] **Step 2: Remove the production dependency on the source package**

Delete `D:\soundseeker\ffmpeg-bundle\ffmpeg.exe` from `resolve_ffmpeg()` candidates. Resolve only an explicit `SFX_FFMPEG`, the portable `resources/ffmpeg/ffmpeg.exe`, or a validated PATH executable during development.

- [ ] **Step 3: Implement bounded preprocessing**

Use:

```python
PREPROCESS_VERSION = "clap-lora-v3-audio-v1"
TARGET_SAMPLE_RATE = 48_000
MODEL_WINDOW_SECONDS = 10
REPRESENTATIVE_RATIOS = (0.1, 0.5, 0.9)
REPRESENTATIVE_THRESHOLD_SECONDS = 300
MAX_DECODE_SECONDS = 24 * 60 * 60
```

Short audio uses the verified model repeat-padding contract. Audio up to five minutes preserves the existing 10-second/5-second-hop aggregation. Longer audio uses three representative windows and L2-normalizes their mean. Record the chosen strategy in the generation manifest, preserve full source duration, and never mix generations with different preprocessing versions.

- [ ] **Step 4: Add fixed-size waveform peaks**

`waveform_peaks(path, bins=1024)` returns interleaved minimum/maximum float32 pairs with finite values in `[-1,1]`. It must stream or window large sources rather than retaining an unbounded full decode.

- [ ] **Step 5: Run focused regression tests**

```powershell
& .\.venv\Scripts\python.exe -m pytest tests\test_audio.py tests\test_runtime.py -q
```

Expected: all preprocessing tests pass and the existing CLAP/UCS gold checks remain valid.

## Task 5: Supervise The Worker From Rust

**Files:**
- Create: `desktop/src-tauri/src/worker/protocol.rs`
- Create: `desktop/src-tauri/src/worker/mod.rs`
- Modify: `desktop/src-tauri/src/lib.rs`
- Test: `desktop/src-tauri/tests/worker_protocol.rs`
- Test: `desktop/src-tauri/tests/worker_supervisor.rs`

- [ ] **Step 1: Write failing Rust protocol round-trip tests**

```rust
#[test]
fn health_request_round_trips_without_private_fields() {
    let request = WorkerRequest::new("req-1", WorkerMethod::Health, json!({}));
    let encoded = serde_json::to_string(&request).unwrap();
    assert_eq!(serde_json::from_str::<WorkerRequest>(&encoded).unwrap(), request);
    assert!(!encoded.contains("api_key"));
}
```

- [ ] **Step 2: Implement a single owned worker process**

During development, spawn `.venv\Scripts\python.exe -m sfx_model_kit.worker`; in portable builds, spawn `resources\python-runtime\sfx-model-worker.exe`. Pipe stdin/stdout/stderr and assign each request a UUID. A dedicated stdout reader routes events/results by request ID; stderr is written to a bounded rotating local log.

- [ ] **Step 3: Implement cancellation and restart limits**

Send a protocol `cancel` first. If no terminal response arrives within 3 seconds, terminate the child. Automatically restart at most three times within five minutes; after that set health to `failed` until the user explicitly retries.

- [ ] **Step 4: Verify the model identity at startup**

Reject the worker unless `model_info` reports dimension `512`, embedding space `clap-lora-v3`, known preprocessing version, model artifact hashes, and both UCS heads available. No arbitrary 512-dimensional vector is accepted.

- [ ] **Step 5: Run worker integration tests**

```powershell
cargo test --test worker_protocol --test worker_supervisor
```

Expected: request routing, concurrent IDs, progress delivery, timeout, cancel, crash, restart limit, and secret/path redaction tests pass.

## Task 6: Register Libraries And Build A Durable Metadata Queue

**Files:**
- Create: `desktop/src-tauri/src/library/mod.rs`
- Create: `desktop/src-tauri/src/library/scanner.rs`
- Create: `desktop/src-tauri/src/library/metadata.rs`
- Modify: `desktop/src-tauri/src/lib.rs`
- Test: `desktop/src-tauri/tests/library_scan.rs`

- [ ] **Step 1: Write failing scan-state tests**

Create a temporary library containing supported audio, ignored files, a broken symlink/reparse point, and one inaccessible entry. Verify deterministic ordering, no traversal outside the root, one recorded failure, and continued scanning.

- [ ] **Step 2: Implement explicit library registration**

Store canonical root, display name, stable UUID, availability, and scan policy. Reject a root that contains the app data/cache directory or is contained by it. A missing network root becomes `temporarily_unavailable`; it is not deleted.

- [ ] **Step 3: Implement persisted tasks and fenced claims**

Every discovered path receives an `ingest_items` row with `pending`, `claimed`, `completed`, or `failed`, plus `claim_generation`, `claimed_at`, and `lease_deadline`. Completion must update only the exact claimed generation; stale workers cannot finish newer work.

- [ ] **Step 4: Add the metadata-first scan pass**

For each file, record canonical path, case-folded path key, filename, extension, size, mtime, duration, sample rate, bit depth when known, channels, availability, and a searchable metadata string. Populate FTS before scheduling CLAP/UCS so the user can search and preview while AI indexing continues.

- [ ] **Step 5: Expose pause/resume/cancel and progress events**

Events use this stable payload:

```json
{"task_id":"uuid","phase":"metadata","discovered":1000,"completed":640,"failed":2,"state":"running"}
```

Pause stops new claims but lets the current bounded batch finish. Cancel prevents further claims and leaves completed rows valid.

- [ ] **Step 6: Run scan tests**

```powershell
cargo test --test library_scan
```

Expected: restart resumes expired claims, missing roots do not mark the entire library deleted, and one bad file does not block later files.

## Task 7: Build And Atomically Activate CLAP/UCS Generations

**Files:**
- Create: `desktop/src-tauri/src/index/mod.rs`
- Create: `desktop/src-tauri/src/index/vector_file.rs`
- Modify: `desktop/src-tauri/src/library/scanner.rs`
- Test: `desktop/src-tauri/tests/vector_generation.rs`

- [ ] **Step 1: Write failing generation recovery tests**

Test a complete generation, a truncated matrix, mismatched ID count, wrong dimension, wrong embedding space, orphan appended row, interrupted activation, and recovery while an older active generation remains searchable.

- [ ] **Step 2: Define the exact generation files**

```text
data/libraries/<library-id>/generations/<generation-id>/
  vectors.f32.tmp
  ids.u64.tmp
  generation.json.tmp
```

Each vector row is exactly `512 * 4 = 2048` bytes. `ids.u64` stores the matching SQLite `audio_files.id`. `generation.json` records schema version, row count, hashes, embedding space, preprocessing version, model hashes, and creation time.

- [ ] **Step 3: Implement append recovery**

Before resuming, compare durable completed rows with file sizes. Trim only orphan trailing bytes beyond the last committed row; reject mid-file corruption. Flush matrix and ID files before committing the SQLite row that references them.

- [ ] **Step 4: Analyze bounded batches through the worker**

Claim at most 16 files in balanced mode. Persist successful CLAP vectors and UCS summaries independently from per-file failures. Foreground text/audio queries stop admission of new analysis batches until active queries finish, following the ReaperAI query-priority pattern.

- [ ] **Step 5: Validate and activate atomically**

Rename `.tmp` files only after length, row count, finite values, unit norms, IDs, hashes, and model identity all pass. In one SQLite transaction mark the new generation `active` and the previous one `ready`; never invalidate the old generation before the new one is complete.

- [ ] **Step 6: Run generation tests**

```powershell
cargo test --test vector_generation
```

Expected: every failure leaves the previous generation active and searchable.

## Task 8: Implement Keyword, Semantic, Audio, And Hybrid Search

**Files:**
- Create: `desktop/src-tauri/src/search/query.rs`
- Create: `desktop/src-tauri/src/search/fts.rs`
- Create: `desktop/src-tauri/src/search/vector.rs`
- Create: `desktop/src-tauri/src/search/fusion.rs`
- Create: `desktop/src-tauri/src/search/mod.rs`
- Test: `desktop/src-tauri/tests/search.rs`

- [ ] **Step 1: Write failing parser and ranking tests**

Cover plain terms, quoted phrases, exclusions, `AND`, `OR`, `library:`, `ucs:`, `format:`, duration filters, empty browsing, malformed expressions, and SQL/FTS injection-like input. All queries must remain parameterized.

- [ ] **Step 2: Implement bounded FTS retrieval**

FTS returns at most 1,000 candidate IDs with normalized BM25 rank and matched-field explanation. Empty queries use indexed database ordering and filters without fabricating an FTS expression.

- [ ] **Step 3: Implement exact mmap cosine retrieval**

Validate generation identity before mapping. Compute normalized dot products over 512-float rows, keep a bounded top-K heap, exclude the reference asset for audio search, and return component score plus generation ID.

- [ ] **Step 4: Implement deterministic RRF**

```rust
pub fn rrf(rank: usize, k: f32) -> f32 {
    1.0 / (k + rank as f32)
}
```

Default `k` is `60`. Hybrid search combines keyword and CLAP ranks, then applies structured filters. Missing CLAP must produce `degraded_components=["clap"]` and a visible keyword-only result, never a fake semantic score.

- [ ] **Step 5: Add text and audio query orchestration**

Text search asks the worker for one English CLAP embedding; Phase 1 accepts English semantic text while retaining Chinese metadata matching. Chinese local translation is enabled only if its extracted Marian model has passed model-kit verification. Audio search asks for one reference embedding and removes the same asset ID from results.

- [ ] **Step 6: Run search tests and a 160k synthetic benchmark**

```powershell
cargo test --test search
cargo test --test search --release benchmark_160k_exact_cosine -- --ignored --nocapture
```

Expected: correctness tests pass. Record measured latency rather than asserting that the machine has already met the final one-second target.

## Task 9: Expose Typed Tauri Commands And Build The Search UI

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
- Test: `desktop/src/components/SearchBar.test.tsx`
- Test: `desktop/src/components/ResultTable.test.tsx`
- Test: `desktop/src/state/useAppStore.test.ts`

- [ ] **Step 1: Write failing UI state tests**

Verify debounced search cancellation, mode switching, stale-response rejection by request ID, multi-selection, keyboard movement, index progress, and explicit degraded-search banners.

- [ ] **Step 2: Define exact frontend DTOs**

```ts
export type SearchMode = "hybrid" | "keyword" | "semantic" | "audio";
export interface SearchResult {
  id: number;
  path: string;
  fileName: string;
  durationSeconds: number;
  score: number | null;
  componentScores: Record<string, number>;
  ucs: { catid: string; labelZh: string; confidence: number }[];
  available: boolean;
}
```

Mirror Rust field names exactly and add a contract test fixture shared through checked JSON snapshots.

- [ ] **Step 3: Expose the Phase 1 command surface**

```text
get_app_status
list_libraries
add_library
start_scan
pause_scan
resume_scan
cancel_scan
search
get_audio_detail
prepare_preview
stop_preview
get_reaper_status
send_to_reaper
```

Every long-running command returns a task/request ID immediately and emits versioned progress events.

- [ ] **Step 4: Build the SoundSeeker-first workspace**

The default screen prioritizes query entry, mode, library/UCS filters, a dense virtualized result table, visible result count/index coverage, right-side metadata/UCS details, and persistent bottom preview controls. REAPER is a destination action, not the primary navigation model.

- [ ] **Step 5: Run UI and contract tests**

```powershell
Set-Location desktop
npm.cmd run test:run
npm.cmd run typecheck
```

Expected: all UI tests pass and no component reads SQLite/filesystem directly.

## Task 10: Add Waveform Preview Without Touching Source Audio

**Files:**
- Create: `desktop/src-tauri/src/preview.rs`
- Create: `desktop/src/components/PlayerBar.tsx`
- Modify: `desktop/src/components/DetailPanel.tsx`
- Modify: `desktop/src/state/useAppStore.ts`
- Test: `desktop/src-tauri/tests/preview.rs`
- Test: `desktop/src/components/PlayerBar.test.tsx`

- [ ] **Step 1: Write failing proxy and cleanup tests**

Verify collision-safe proxy names, reuse by source path/size/mtime key, bounded FFmpeg timeout, cancellation, corrupt output rejection, and cleanup that refuses any path outside `data/cache/proxies`.

- [ ] **Step 2: Implement an app-owned preview proxy**

Run the reviewed portable FFmpeg executable with an explicit argument array, no shell, and no inherited stdin. Write PCM WAV to a random `.tmp`, decode/probe it, then atomically rename. Never write beside the source audio.

- [ ] **Step 3: Implement waveform and transport state**

The player shows 1,024 min/max peak pairs, play/pause/stop, click-to-seek, current time, duration, volume, and one active preview owner. Selecting a new result stops the previous preview before claiming the next one.

- [ ] **Step 4: Run preview tests**

```powershell
cargo test --test preview
Set-Location ..
npm.cmd run test:run -- PlayerBar
```

Expected: preview files remain under the app cache; source hashes and timestamps are unchanged.

## Task 11: Build The Minimal Transactional REAPER Bridge

**Files:**
- Create: `resources/reaper-bridge/SFXDesk_Bridge.lua`
- Create: `resources/reaper-bridge/sfxdesk/json.lua`
- Create: `resources/reaper-bridge/sfxdesk/protocol.lua`
- Create: `resources/reaper-bridge/sfxdesk/project.lua`
- Create: `resources/reaper-bridge/sfxdesk/import.lua`
- Create: `resources/reaper-bridge/tests/run.lua`
- Create: `resources/reaper-bridge/tests/test_protocol.lua`
- Create: `resources/reaper-bridge/tests/test_import.lua`

- [ ] **Step 1: Port only reviewed ReaperAI primitives**

Retain the upstream MIT notice for the reviewed JSON and transaction logic. Do not copy the old ReaImGui UI, HTTP client, LLM providers, Milvus code, PANNs code, or bundled third-party DLLs.

- [ ] **Step 2: Write failing pure-Lua protocol tests**

Accepted request:

```json
{"protocol":1,"request_id":"uuid","command":"project_get_info","params":{}}
```

Reject duplicate IDs, unknown commands, control characters, over-1-MiB requests, relative paths, traversal, more than 100 files, and files that do not exist at execution time.

- [ ] **Step 3: Implement atomic file IPC**

Use an app-owned bridge directory with `requests`, `responses`, and `status`. Writers create a random temporary file, flush/close, then rename to the final `.json`. The Lua defer loop processes each request ID at most once and writes the response before its ready marker. Heartbeat includes protocol, bridge version, REAPER version, project ID/path/name, edit cursor, and timestamp.

- [ ] **Step 4: Implement the exact Phase 1 commands**

```text
ping
project_get_info
insert_files
focus_created_items
```

`insert_files` accepts `separate_tracks` or `same_track_sequence`, snapshots live project identity, prepares all sources before mutation, wraps the operation in one `Undo_BeginBlock2`/`Undo_EndBlock2`, pairs `PreventUIRefresh(1/-1)`, validates created track/item/take pointers, reads back names/positions, and returns GUIDs.

- [ ] **Step 5: Implement verified rollback**

On failure, close the Undo block, verify its label with `Undo_CanUndo2`, run one `Undo_DoUndo2`, and verify created objects are gone. If rollback cannot be proven, return `rollback_failed` visibly; never report success.

- [ ] **Step 6: Run fake-API tests**

```powershell
lua resources\reaper-bridge\tests\run.lua
```

Expected when a Lua interpreter is available: `ALL SFX DESK BRIDGE TESTS PASSED`. If no interpreter exists, do not install one automatically; run the same harness inside REAPER during Task 13.

## Task 12: Connect The Desktop To REAPER And Require Confirmation

**Files:**
- Create: `desktop/src-tauri/src/reaper/protocol.rs`
- Create: `desktop/src-tauri/src/reaper/mod.rs`
- Create: `desktop/src/components/ReaperSendDialog.tsx`
- Modify: `desktop/src/lib/backend.ts`
- Modify: `desktop/src/state/useAppStore.ts`
- Modify: `desktop/src-tauri/src/lib.rs`
- Test: `desktop/src-tauri/tests/reaper_bridge.rs`
- Test: `desktop/src/components/ReaperSendDialog.test.tsx`

- [ ] **Step 1: Write failing handshake and timeout tests**

Cover missing bridge, stale heartbeat, protocol mismatch, project change between confirmation and execution, malformed response, timeout, late response, and duplicate retry protection.

- [ ] **Step 2: Implement truthful bridge status**

Connected means a fresh heartbeat plus a successful request/response `project_get_info` whose protocol and project identity agree. A running `reaper.exe` process alone is never sufficient.

- [ ] **Step 3: Implement the send confirmation dialog**

Display destination project, cursor position, insert mode, ordered file list, missing-file warnings, and the resulting Undo label. Disable confirmation if the project changed or any selected file became unavailable.

- [ ] **Step 4: Implement at-most-once writes**

Use one UUID per confirmed operation. A timeout does not automatically resend. A late success is reconciled into transfer history; a manual retry always uses a new ID and warns that the previous result is unknown.

- [ ] **Step 5: Record only validated receipts**

Insert `reaper_transfers` only after validating project identity, command ID, created GUIDs, and success state. Store failures separately in diagnostics without claiming files were inserted.

- [ ] **Step 6: Run bridge contract and UI tests**

```powershell
cargo test --test reaper_bridge
Set-Location ..
npm.cmd run test:run -- ReaperSendDialog
```

Expected: no write command is replayed automatically and every success has a validated REAPER receipt.

## Task 13: Complete The Vertical-Slice Verification And Portable Build

**Files:**
- Create: `tests/fixtures/audio/fixture-manifest.json`
- Create: `scripts/build_portable.ps1`
- Create: `scripts/verify_portable.ps1`
- Create: `scripts/worker_entry.py`
- Create: `docs/verification/phase-1-report.md`
- Modify: `README.md`

- [ ] **Step 1: Build a deterministic fixture library**

Generate short WAV fixtures for impact, door, ambience, mechanical, and footstep categories plus one corrupt file. Record filenames, durations, SHA-256, expected searchable terms, and only broad expected UCS families; do not overfit exact production-model rankings.

- [ ] **Step 2: Run all automated suites**

```powershell
& .\.venv\Scripts\python.exe -m pytest tests -q
Set-Location desktop
npm.cmd run test:run
npm.cmd run typecheck
npm.cmd run build
Set-Location src-tauri
cargo test
cargo clippy --all-targets -- -D warnings
cargo fmt --check
```

Expected: every command exits `0`. Report exact test counts and any explicit skips.

- [ ] **Step 3: Run a clean-data end-to-end test**

From an empty temporary data directory: add the fixture library, observe metadata search before AI completion, finish CLAP/UCS indexing, run keyword/semantic/hybrid/audio searches, inspect scores, prepare and play a proxy, restart the app, and confirm state/search recovery.

- [ ] **Step 4: Perform the real REAPER round trip**

Install or locate `SFXDesk_Bridge.lua` through the app UI only after the user confirms the target REAPER resource path. In a disposable REAPER project, verify handshake, single-file insert, separate-track multi-insert, same-track sequence insert, created-item focus, one-step Undo, timeout behavior, and project-change rejection.

- [ ] **Step 5: Build the portable directory**

First create the worker runtime without requiring Python on the target computer:

```powershell
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --name sfx-model-worker --collect-all onnxruntime --collect-all tokenizers scripts\worker_entry.py
```

`scripts/worker_entry.py` imports and calls `sfx_model_kit.worker.main`. Copy the complete generated `dist\sfx-model-worker` directory to `resources\python-runtime`; do not copy the development `.venv`.

`scripts/build_portable.ps1` must assemble:

```text
SFXDeskPersonal/
  SFXDesk.exe
  resources/models/
  resources/python-runtime/sfx-model-worker.exe
  resources/python-runtime/_internal/
  resources/ffmpeg/
  resources/reaper-bridge/
  data/
  README.txt
```

It must fail if model hashes, Python worker, FFmpeg, bridge version, or embedding-space metadata are missing. It must not include `D:\soundseeker`, ReaperAI runtime data, caches, tokens, databases, logs, or third-party REAPER DLLs.

- [ ] **Step 6: Verify from a copied location**

Copy the portable directory to a different path, start it with an empty `data`, run model/FFmpeg/database/bridge diagnostics, scan the fixture library, search, preview, and connect to REAPER. Confirm no registry requirement and no dependency on the development checkout.

- [ ] **Step 7: Write evidence, not assumptions**

`docs/verification/phase-1-report.md` records build hashes, commands, exit codes, test counts, portable launch location, model identity, fixture results, measured search latency, REAPER project used, Undo evidence, source-file fingerprints, and remaining listening/UI acceptance gaps.

## Self-Review Checklist

- [ ] The phase implements a complete scan-to-search-to-preview-to-REAPER path, not disconnected demos.
- [ ] SoundSeeker remains the product reference; ReaperAI is limited to selected safety mechanisms.
- [ ] No PANNs, Milvus, Docker, Flask, online LLM, ElevenLabs, account, marketplace, or cloud feature enters Phase 1.
- [ ] Every source audio operation is read-only; app-owned cache/output paths are validated separately.
- [ ] `clap-lora-v3`, 512 dimensions, preprocessing version, and model hashes are verified at every vector boundary.
- [ ] Metadata search becomes available before background CLAP/UCS indexing finishes.
- [ ] A failed generation cannot replace a valid active generation.
- [ ] Worker and REAPER write requests have IDs, cancellation/timeout behavior, and no unsafe automatic replay.
- [ ] REAPER success requires a real round trip and GUID receipt; process existence alone is insufficient.
- [ ] Automatic tests, structural verification, runtime REAPER evidence, listening acceptance, and visual acceptance are reported separately.

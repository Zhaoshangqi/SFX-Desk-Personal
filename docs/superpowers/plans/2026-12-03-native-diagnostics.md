# Native Worker Diagnostics Implementation Plan

> **For agentic workers:** Use executing-plans to implement this plan inline, task by task. Do not delegate or deploy to production.

**Goal:** Distinguish missing runtime, failed startup and lost worker connection, and export a bounded privacy-safe report without starting the worker.

**Architecture:** Extend the existing WorkerHost with a read-only status snapshot and typed public errors. Add an independent Rust diagnostics module and native Tauri commands. A small React component in the existing management diagnostics section calls these native commands, not worker_request.

**Tech Stack:** Existing Rust/serde_json/Tauri and React/Vitest only; JSON export avoids a new archive dependency.

## Approved Design

- Missing executable is checked before charging the restart budget. Actual startup attempts remain limited to three per minute. Repeated failures retain their underlying reason.
- UI error codes: `worker_runtime_missing`, `worker_runtime_unreadable`, `worker_start_failed`, `worker_disconnected`, `worker_restart_limited`. Worker RPC application errors and cancellation remain unchanged.
- Snapshot is read-only and never starts a worker. Report records component presence, status and allowlisted lifecycle events only. No raw errors, user queries, file paths, session IDs, audio, models, index, minidumps, environment or arbitrary log files.
- Read at most the last 256 KiB of the known lifecycle log and keep at most 100 allowlisted events; unknown fields and malformed lines are omitted. Report maximum 256 KiB.
- Export to an existing canonical local non-C directory with create_new and a unique JSON filename. Reject C drive and network/device destinations, including aliases resolving there. Do not overwrite files or upload.
- Missing worker at a fully portable startup still follows existing fail-fast policy; this round does not bypass WebView2/portable bootstrap requirements. Native diagnostics work whenever the main UI is running, including subsequent worker loss and the existing non-portable personal package. State this boundary clearly.
- No production changes, database migrations, file recovery, AV settings, new scan or model initialization.

## Task 1: Isolated Baseline

- [x] Create `codex/sfx-native-diagnostics` worktree on E and attach to this chat.
- [x] Run Rust library baseline and targeted frontend baseline with existing E-drive dependencies.
- [x] Record any pre-existing failures separately; do not hide them in changed tests.

## Task 2: Worker Failure Classification

Files: `desktop/src-tauri/src/worker.rs`, `desktop/src-tauri/src/worker/health.rs` and existing worker tests.

- [x] First add a regression that calls missing-runtime requests four times and asserts every error code is `worker_runtime_missing`, with zero charged starts.
- [x] Run this test and observe the existing `operation_failed` result.
- [x] Extract runtime command resolution used by preflight and actual startup, inspect metadata before budget reservation and retain the original error in HostState.
- [x] Convert connection errors to PublicError, preserving existing RPC and cancellation mappings. Runtime-disconnected errors are identified from router state, not arbitrary error-message substring matching.
- [x] Add a read-only status snapshot with current/last failure codes and recent-start count; no raw error text is exported.
- [x] Test retained reason, missing packaged/development runtime, restored-file state, no-worker snapshot and portable fallback rejection.

Example assertion:

```rust
for _ in 0..4 {
    let error = host.request_scheduled(&layout, "health", json!({}), None).unwrap_err();
    assert_eq!(error.code, "worker_runtime_missing");
}
assert_eq!(host.snapshot().recent_starts, 0);
```

## Task 3: Independent Report

Files: `desktop/src-tauri/src/diagnostics.rs`, `commands.rs`, `lib.rs`.

- [x] Write tests for exported allowlist, bounded tail, C/network rejection, actual C-target junction rejection, unique exports and worker independence; observe initial export/allowlist failures.
- [x] Implement report schemaVersion 1 with app version, OS/architecture, safe worker state, component presence and selected lifecycle event names/timestamps/numeric exit code.
- [x] Parse only the fixed lifecycle filename with bounded reads. Never copy its free-text `details`, session, path or reason.
- [x] Export UTF-8 JSON directly with create_new after canonical destination validation, enforce byte limit and remove only a newly created incomplete report if writing fails.
- [x] Register `worker_diagnostics` and `export_diagnostics` as spawn_blocking native commands, without accessing the database or worker.request.

Privacy fixture:

```rust
let hostile = r#"{"event":"connection_failed","time":"2026-12-03T00:00:00Z","details":{"reason":"E:/Private/secret.wav token=private"},"session":"private"}"#;
// Serialized report must retain the event, but not Private, secret.wav, token or session.
```

## Task 4: UI and Contracts

Files: `desktop/src/WorkerDiagnostics.tsx`, `WorkerDiagnostics.test.tsx`, `lib/backend.ts`, `App.tsx`, existing stylesheet.

- [x] Add failing tests with request() throwing: native refresh/export must still work and must not call request().
- [x] Add optional native methods to DesktopApi for compatibility with existing fixture APIs.
- [x] Add read-only state/failure display and refresh/export commands in the existing diagnostics section. Include pending, cancelled chooser, failed export and success-path states; prevent repeated submissions.
- [x] Tests verify readable structured-error messages, preserved latest status, no misleading success on failure, and stale response protection when unmounted.

## Task 5: Verification and Handoff

- [x] Rust default 184 and portable 193 library tests; frontend full 1448 tests plus 2 additional cases, typecheck and build.
- [x] Review diff and test export artifact for sensitive strings; verify original source worktree unchanged.
- [x] Build embedded-frontend native candidate instead of a dev-server fixture. Verify actual native IPC/export with missing and complete runtime resources, inspect screenshots at 1440x900 and 1024x680, and close all task-owned app processes.
- [x] Retain source changes in the isolated branch; no automatic merge, push or production install.
- [x] Record real counts, warnings, scope and artifact sizes in `docs/verification/2026-12-03-native-diagnostics.md`.

## Execution Environment

Use the existing toolchain `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo` and Rustup home beside it. Set `CARGO_TARGET_DIR`, TEMP and TMP to `E:\zhaoshangqi\AI\Reaper\.work\soundvault-review-20261203` subdirectories. Use existing Node dependencies via an E-to-E directory junction and put new Vite/test output in the isolated checkout. Never fall back to C-drive caches.

Commands (from isolated checkout):

```powershell
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib --offline
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib --features portable-distribution --offline
npm.cmd --prefix desktop run test:run
npm.cmd --prefix desktop run build
```

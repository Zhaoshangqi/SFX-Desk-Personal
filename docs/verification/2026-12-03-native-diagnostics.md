# Native Diagnostics Verification

Date: 2026-12-03. Branch: `codex/sfx-native-diagnostics`, based on `feef1ca86d7f9a077324e05139da9a1ae3f0efa4`.

## Changes

- Missing/unreadable runtime files are checked before reserving a startup attempt.
- Startup failure, lost connection and restart limiting have distinct public codes. Limiting retains the underlying failure; cancellation and application RPC errors keep their existing codes.
- Native `worker_diagnostics` and `export_diagnostics` do not call the worker or database.
- Export schema 1 is JSON, not an archive of raw logs. It contains app/platform identifiers, safe worker status and at most 100 allowlisted lifecycle events from at most 256 KiB of the known log tail. It excludes paths, session IDs, free-text reasons, search queries, audio, models, indexes and dumps.
- Export validates both the requested and canonical destination, rejects C/network/device paths, creates a unique file exclusively and caps the report at 256 KiB.
- The management diagnostics section has refresh/export controls, pending/error/cancel states and stale completion protection.

## Automated Evidence

| Check | Result |
| --- | --- |
| Baseline Rust library | 174 passed after connecting the isolated checkout to the existing E-drive Python environment |
| Baseline related frontend | 5 passed |
| Missing runtime regression before fix | Failed with operation_failed instead of worker_runtime_missing |
| Startup/disconnection regressions before fix | Both failed with operation_failed |
| Native export tests before implementation | 3 failed as expected |
| Runtime restored status regression before fix | Failed with failed instead of idle |
| Final default Rust library | 184 passed, including missing development Python |
| Final portable-distribution Rust library | 193 passed |
| Full frontend, maxWorkers=2 | 81 files, 1448 passed |
| Final diagnostics + related frontend | 11 passed, including 2 additional stale-chooser/refresh-error cases added after the full run |
| TypeScript and frontend production build | Passed |
| Native desktop, custom-protocol build | Passed; linker emitted its informational library/object creation warning |

The first unrestricted frontend run produced 46 failures, primarily five-second timeouts, with many concurrent workers. The unchanged tests passed when rerun with two workers; no timeout or assertion was relaxed. Existing jsdom HTMLMediaElement not-implemented warnings remain; these tests are not listening validation.

## Real Native Tests

Used Playwright over an isolated WebView2 loopback debugging port, with all test data and browser profiles on E. Both test app processes were closed after verification.

Missing worker:

- Four native worker requests returned worker_runtime_missing.
- Snapshot reported unavailable, zero startup attempts and no restart limit.
- Native export wrote a 509-byte valid JSON report.
- C-drive export was rejected.
- Panel and button widths fit 1440x900 and 1024x680 viewports; screenshots inspected.

Complete runtime resources:

- Isolated candidate reused the existing E-drive packaged resources through a directory junction, without duplicating models.
- Real worker emitted spawned and ready and the native UI reported ready with one startup attempt.
- Native export wrote a 661-byte report containing the allowlisted real startup events.
- C-drive export rejection and both viewport checks passed again.

Automated UI tests cover the export button and directory-chooser cancellation. Native end-to-end export was invoked over actual Tauri IPC with a fixed E-drive destination; the native OS chooser itself was not automated.

## Artifacts And Boundaries

- Candidate: `E:\zhaoshangqi\AI\Reaper\.work\soundvault-review-20261203\candidate`.
- Final missing-runtime evidence: sibling `native-verification-final\verification.json` and screenshots.
- Ready-state evidence: sibling `native-verification-ready\verification.json` and screenshots.
- Build cache: sibling `cargo-target`, approximately 6769.6 MiB (6.61 GiB).
- Upstream sparse source clone: sibling `SoundVault`, approximately 15.5 MiB.
- Missing-runtime test profile: sibling `native-profile`, approximately 28.8 MiB.
- No model or production-index copies were made. Candidate data starts empty; it is not a replacement for the user's production data.
- No production SFX Desk, Soundminer, public-share audio, REAPER project, main-branch source, Git remote or security settings were changed.
- Original main checkout is still clean (`main...origin/main`). No task-owned app/worker process or loopback debug listener remained at the final check.
- Candidate executable SHA-256: `ce5ad032311e717bdeb6d0cb1bb01e56eee730fae78596025b4594d7f44cdcab`.
- No production-library search, audio listening or DAW transfer acceptance was performed.
- Fully portable startup still fails early if mandatory bootstrap resources are missing. Diagnostics require a running native main window; this round deliberately does not bypass portable bootstrap or WebView2 requirements.
- Runtime present means a regular file was found, not an integrity/signature guarantee. Ready means the existing worker handshake completed, not that every model/search/audio workflow passed.
- This work borrows product ideas from SoundVault but does not copy its implementation.

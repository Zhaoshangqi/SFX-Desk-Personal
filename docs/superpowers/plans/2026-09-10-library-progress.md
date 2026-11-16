# Added Library Progress Implementation Plan

**Goal:** Make metadata extraction, semantic/UCS indexing and classification refresh observable and reliable without disrupting audition/search.

**Architecture:** Schema8 main-data receipts plus bounded owned per-job progress JSON; backend commits precede UI counters. Extractor, job pipeline and progress UI have separate ownership. No source writes or new dependency installation.

**Tech Stack:** Existing Python/SQLite/NumPy/SoundFile/FFmpeg and React/TypeScript/Tauri.

## Status

- Completed: Inspect indexer/schema/status controller; user approved design.
- Completed: Fail-first metadata reader, progress accounting and UI/refresh integration.
- Completed: Review and test metadata backfill, pause/retry, source identity, search parity and UI ownership. 193 scoped backend tests and frontend groups passed; review corrections verified.
- Completed: Published verified1135 candidate through the fixed launcher; app/worker hashes and personal-data/default binding checked, prior1040 hash unchanged. Tagged frozen scan/reuse/restart and isolated native UI category-refresh/layout gates passed; no personal-profile rescan. Sustained GUI frame-rate, human listening, actual REAPER drop and full historical acceptance remain explicitly deferred.

## Work slices

1. Agent metadata-only: `embedded_metadata.py`, its tests. API `extract_metadata(path, check_cancel=None) -> dict` returns version/state/fields/provenance/warnings. State extracted/empty/unsupported; genuine failures raise. Fields description/keywords/vendor/collection. Bound all file reads, XML and tag text; skip audio data, support WAV BEXT/INFO/iXML and common tagged containers through existing capabilities. Tests include real byte fixtures, encodings, malformed/large inputs and source hash preservation.
2. Parent indexer: `index_progress.py`, `desktop_indexer.py`, dedicated tests. Preserve existing IDs/annotations, backfill unchanged files lacking current extraction receipts, commit metadata before counters, independently account vector/UCS failures and reuse, maintain cooperative pause/cancel, and make persisted progress discoverable through existing jobs RPC. Test old fixture incremental behavior and new missing-tag/failure paths before production edits.
3. Agent UI-only: `IndexProgressPanel.tsx`, CSS, `status-controller.ts`, focused App integration and tests. Consume the published version1 contract, replace old sidebar job block with footer, refresh only when catalog-changing jobs need it, show refresh receipt state and allow per-library incremental backfill. Keep search and player interactions unchanged. Test stale APIs, failures, double actions, collapsed height and Escape/hotkey ownership.
4. Parent verification: `.venv/Scripts/python.exe -m pytest tests/test_desktop_indexer.py tests/test_index_progress.py tests/test_embedded_metadata.py`; changed frontend/status/playback suites run with bounded workers. Isolated packaged synthetic metadata scan/backfill proves vectors/UCS reuse and saved status across restart. Reuse native search screenshot controls and prior preview parity. No shared pytest basetemp across concurrent runs.
5. Publish new candidate using `scripts/build-personal.ps1 -CandidateName <new> -DataRoot E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`, preserve prior1040 candidate, record hashes/results/limits and only then update fixed launcher. No Git checkout is present; no branch or commit is requested.

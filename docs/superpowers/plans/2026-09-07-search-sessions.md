# Stable Search Implementation Plan

**Goal:** Complete global sorting, stable pagination and refinement of the entire executed result set in the independently offline desktop app.

**Architecture:** Compute eligible ranked IDs once, retain compact bounded in-memory snapshots, and retrieve later pages by opaque session ID. Refinement intersects the full parent snapshot. Keep existing four sort values and persisted search/backup v1 unchanged. Scoped searches are temporary and cannot masquerade as reproducible saved searches/history.

**Tech Stack:** Python/SQLite/NumPy, React/TypeScript, Tauri, pytest/Vitest.

## 1. Search contract and backend — completed
- [x] Add failing service tests for global sort beyond page candidates, all search modes, random pagination, whole-result refinement, expiry and invalid options.
- [x] Add `src/sfx_model_kit/search_sessions.py`: compact immutable rank arrays, 15-minute TTL, maximum eight snapshots / two million retained rows, explicit expired/oversized errors.
- [x] Update `desktop_service.py`: validate before work; full matching candidate pools; stable BM25/RRF ties; sort entire result set; `session_id` pages; `within_session` refinement; no repeated inference/history writes for pages.
- [x] Focused search/service tests passed (14); review capacity regression included in final suite.

## 2. Desktop search workflow — completed
- [x] Add failing `desktop/src/Workspace.test.tsx` tests for draft-independent paging, executed sort restoration and scoped-save prevention.
- [x] Update App/contracts: sort selector, token-based pages, whole-result refinement control, exact snapshot counts and scope warning; saved/history restoration resets temporary scope.
- [x] Final frontend 17 tests and production build passed, including the review audio-scope regression.

## 3. Packaging and acceptance — completed
- [x] Independent review findings reproduced, fixed and rechecked. Final Python 95 passed in 1061.13 seconds; Rust 30 passed (2 ignored fixture entrypoints); frontend 17 passed. Clippy/rustfmt/TypeScript/Vite passed.
- [x] Portable build completed before packaged acceptance. Worker smoke, isolated 451-record native UI QA, and 157,738-record copied-personal-catalog QA passed on the current worker hash. Reports retained under `reports/search-ui-2026-09-07.json`, `reports/search-catalog-2026-09-07.json` and `reports/packaged-worker-2026-09-07.json`. All owned QA processes exited.
- [x] README and portable guides/checkpoint document scope, snapshot limits and remaining full-product work. No original SoundSeeker writes, installations, branches or commits.

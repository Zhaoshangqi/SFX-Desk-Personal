# Library workspaces and startup latency

## Scope

- Named groups of existing imported libraries, persisted in existing app settings. Top-bar selection restricts fresh text, similarity and batch searches; an empty group returns zero, not the entire catalog. Adding a directory joins its new library ID to the initiating group without a second scan.
- Historical results retain their executed library scope. A mismatch notice distinguishes them from the currently selected workspace. Result refinements remain bound to their complete parent snapshot, including when workspace changes are pending.
- Exact result-category counts come from complete transient or durable snapshots, not the visible page. Chips are ordered by descending count, use UCS translations, and refine the parent without changing its ranking. Classification updates trigger a fresh count, and durable nodes do not depend on an expired transient session.
- Left-hand category counts use the selected group. Missing-library groups have an explicit repair route without selecting an invalid scope. Removing a group does not remove audio or library records.
- History actions are permanently visible in the independently scrolling 200px history region. Common filter selects are 28px high with corrected padding. The original-index migration card appears only through the explicit import tab, not startup or normal library management.

## Startup evidence

The actual repeated cost was parsing every catalog row's metadata to establish primary eligibility. A bounded, checksummed, revision-validated E-drive cache now stores only per-ID eligibility flags. It preserves live per-file revision checks, trusted schema and database identity, malformed-metadata behavior, cancellation, and atomic publication. Unusable or outdated caches fall back to authoritative metadata.

Same isolated 157,738-record profile, new Python processes, OS cache not flushed:

| Measurement | Before | Cache miss/build | Final cache hit |
| --- | ---: | ---: | ---: |
| First browse | 3442 ms | 3228 ms | 1239 ms |
| Eligibility | 2658 ms | 2519 ms | 545 ms |
| Metadata rows parsed | 157738 | 157738 | 0 |
| Live revisions checked | 157738 | 157738 | 157738 |

All 141,858 result IDs in complete order, rank-row hash, totals and first/second/last pages match the baseline. This is a backend measurement, not a GUI-startup or p95 guarantee. The first upgraded launch must build its cache; later catalog changes can require rebuilding. Imports and model preparation remain separate costs. Source evidence: `.cache/first-use-20260910/primary-eligibility-startup-summary.md` and its four fresh-process JSON samples.

## Automated verification

- Final parent frontend run: **65 files / 1228 tests passed**, 90.07s, `.cache/library-workspaces-frontend-final-v3.log`.
- TypeScript checking and frontend production builds pass. Full Python worker rebuilt for candidate v1; candidate v3 reuses that exact newly rebuilt worker and includes the missing-group repair UI and corrected durable workspace-filter validation.
- Eligibility persistence/cache/service regression: **150 passed**, including corrupt files, capacity, rollback, new/deleted/reinserted IDs, metadata changes, cancellation, retired owners and publication races.
- Workspace/sidebar/facet and related integration regression: **62 passed**; final category-count ordering adjustment: **19 facet tests passed**. See `docs/library-workspaces-result-facets-contract.md` and `.cache/workspaces-facets-recovery-final.xml`, `.cache/result-facets-order-final.xml`.
- Startup native targeted tests: **35 passed**, plus the separately executed opt-in diagnostic; related Python catalog/store tests: **65 passed**. This is not a claim that the entire Python/Rust repository suite ran.
- Independent review found stale similarity-column filters, transient-only facet restoration, stale post-index counts, and delayed-batch parent mixing. Each was fixed. Parent tests also reproduce and fix old/new queries submitted while workspace loading is delayed, and repair inactive missing-library groups without searching their invalid scope.
- Existing test fixtures were adapted to the new explicit import navigation, typed workspace response and asynchronous admission. Scope, owner lifetime, cancellation and snapshot-expiry assertions remain enabled. JSDOM's unimplemented media-method notices are not native audio validation.

## Package acceptance

Published candidate: `portable-candidates/library-workspaces-20260910-v3/SFX Desk Personal`. `Start-SFX-Desk.cmd` selects it; all prior candidates remain available. Normal exit/reopen is required to leave the old running app. No re-import or rescan is required.

- App SHA-256: `71400befae03eacd9f9111ca9ed956e381899d1ceeaff34035c3fa4b61afcfbe`.
- Newly rebuilt worker SHA-256: `77ddcf56415f8893e7cc40b7c43cb8028c7b37b59c1614cecf4aca7519b363be`.
- Shipping sidecar retains `E:/zhaoshangqi/AI/soundseeker-model-kit/personal-data/default`. Native QA overrides that with the explicitly verified isolated `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data` profile and three synthetic audio fixtures.
- Final native report: `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data/library-progress-ui-738894de55ee49268a7aa07953a20c76/report.json`. `passed`, `uiChecksPassed`, `sourceUnchanged`, health identity and workspace `nativeVerified` are true; error is null. Cleanup exits 0 with no remaining owned PIDs, and the exact initial workspace state is restored.
- Real native CRUD, full/empty/all-library switches, category counts, durable parent refinement, one-record pagination probes and unchanged ranking pass. The original-index import panel is not opened during QA. New-library automatic membership and inactive missing-group repair additionally have component/backend coverage; the native test does not import a new production library.
- 1920x1024, 1440x900 and 1280x900 layouts pass region/overflow/select checks. History actions remain permanently accessible within their bounded section. Workspace switching, library/index/batch navigation, path browsing, thumbnails, row audition and keyboard playback checks pass.
- A real isolated incremental scan verifies progress and subsequent result-facet refresh without rerunning the active search or replacing preview. Categories are unchanged because this is a reuse scan. Deliberately malformed fixture iXML remains an explicit partial failure; no artificial success is substituted.
- Visually inspected 1920x1024 and 1280x900 workspace/search captures and the index/player view. Uniform test tones legitimately produce rectangular waveform thumbnails.
- Final harness self-tests: **37 passed** (21 base + 16 workspace), `.cache/library-workspaces-harness-final.log`.

The initial v2 native run exposed a real frontend descriptor bug: persisted `libraryIds` arrays were rejected by the old scalar-only search-tree validator. Added save/reopen and malformed-array regressions, then fixed the validator; 33 focused tests and the final full suite pass. The harness also incorrectly assumed a native CDP page always has `viewport_size`; it now obtains actual window dimensions when absent. Failed report `library-progress-ui-dca688f95acf4564aaaad68762e382b8/report.json` is retained. Its two receipt-verified QA groups were removed using `scripts/cleanup_failed_workspace_qa.py` after verified owned-process shutdown; source audio stayed unchanged. v3 passed a fresh complete run rather than reusing partial v2 evidence.

## Boundaries

No installation, Git commit, original SoundSeeker/index modifications, actual personal-profile runtime opening, production audio scan or user-app termination. Development and test artifacts remain on E:. Source models and retrieval ranking algorithms are unchanged. Native listening and new REAPER transfer acceptance are not claimed by the unit tests.

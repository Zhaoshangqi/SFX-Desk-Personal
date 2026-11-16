# Startup First Page Implementation Plan

## Approved design

Show a validated local first-page cache without waiting for complete search, models or facets. Refresh the real search snapshot in the background. Never present a cache as a current pageable search session. No background resident process. Existing visible-row waveform scheduling is retained.

## Contract and safety

`app_settings.startup_catalog_v1` contains a bounded JSON object: version=1, revision (uppercase hex of catalog_search_revisions.revision), schemaVersion, workspaceSettings (exact raw library_workspaces_v1 value or null), results (at most 200 public records), total. The Python producer only writes a complete blank first-page browse matching the current active workspace, with no other filters, and only when the original pinned catalog revision still matches. Cache failures must not fail search. No schema migration or original index edits.

Rust reads it with a pinned transaction, bounded payload, validates revision, schema and workspace settings, validates records and their current IDs/library membership, and returns null on cache miss/corruption. Native workspace reads return the same public workspace shape with fail-closed validation. Both reads avoid Python/model initialization and source-file/network probing.

Frontend starts reading after the existing workspace controller resolves through the native fast workspace endpoint. Applies cache only while the original startup request/API/column still owns the view; user actions, new search or full results supersede it. Cached rows remain provisional, no snapshot ID, no fabricated history or paging. Explicit cache-loading text; background errors cannot silently masquerade as an empty library.

## Steps

- [completed] Implement and test bounded Python cache publication and native cache/workspace readers. Native reader normal/portable tests: 20 each passed. Python startup/cache/warmup: 93 passed, 1 existing external-reference cancellation test excluded after reproducing with cache disabled. All 51 new cache cases passed. Missing-cache warmup does not create or change history/session snapshots.
- [completed] Integrate provisional first-page UI with stale-response and workspace isolation regressions. Typecheck and 1358 frontend tests passed; no snapshot/history fabricated by cache.
- [completed] Validate native first display on the owned 157807-row profile. Cached display measured at 1028ms and 2821ms from process launch (161ms and 1089ms after page availability). Miss: 4117ms; automatic seeding confirmed, no original-data changes or test processes left behind.
- [completed] Switch launcher after final backend verification. Separate startup-first-page-20260911-v1 candidate built and launcher selected; previous v3, original personal data and clean delivery ZIP preserved. Launcher backup is .cache/Start-SFX-Desk-before-first-page-20260911.cmd.

## Delivery measurements

Owned 157807-row copy, cached launches: 1028ms, 2821ms, 723ms until 200 rows displayed. Page-to-rows: 161ms, 1089ms, 78ms. These are measured samples, not a guaranteed subsecond launch on every machine. Cache miss: 4117ms, automatically generated cache verified. Final run waited for an actual visible `.category-group` (5351ms), replacing an earlier invalid empty-text selector; earlier category timings are not acceptance evidence. No JavaScript page errors, job states unchanged, all owned processes cleaned up.

Evidence: .cache/startup-preview-full.log; .cache/audit-20260911-python/startup-catalog-targeted-final.log; .cache/audit-20260911-rust/startup-catalog-*; .cache/audit-20260911-frontend/startup-native-{24b63938,1ab19189,98cf2c84,14b6ed10}/report.json. Production code frozen at Python hashes F7C9F8589C5B9DEFF0E1343477D547917D7BEBDB17A6298C01A4DC3CCB4B8C5E and 916C0940D7DFEACA5D1CEE95AF58D962D4F37EF0471BAB21E02C0AD98321911F.

## Acceptance

Target cached rows within 1 second of the main page becoming available; cold creation/miss falls back safely and is measured separately. Validate empty history, warm restart, revision/workspace changes, corrupt cache, unavailable source roots and user-action races. All builds/cache/test output stay on E. No claim of subsecond full process launch without measured evidence.

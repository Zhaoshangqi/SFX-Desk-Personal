# Frontend library usability hotfix — 2026-09-09

Status: frontend implementation and CLI validation complete; ready for parent build. No build/package or real GUI/audio verification performed here.

## Scope and behavior
- Default Simplified Chinese category/subcategory labels with English switch and exception-safe localStorage; both languages and CatID remain searchable. Navigator and UCS filter share language. Missing translations fall back to original names; CatID/count/filter payloads unchanged.
- Search history/tree defaults to a compact single row. A bounded absolute-positioned drawer retains the mounted tree, all nodes/actions/statuses and rename drafts. Keyboard open, Escape/close and focus return are covered. Opening history does not cancel pending startup restoration.
- Migration UI matches health.importedLibraries.sourceLibraryId only to native status.libraryId. Imported counts remain visible when the source is unavailable/not ready; unsafe update actions are disabled. No identity inference from names/counts/owned IDs. Current health.dataRoot is visible in library management and is not reused across API lifetimes.
- import_index reused=true shows “已是最新，无需重复导入”; older responses without reused retain prior success behavior. Original import payload, owned-status refresh, subsequent search and API-lifetime guards remain intact.
- No backend/package/build/docs edits, installations, Git commands, desktop/browser/GUI/DAW/OLE/clipboard operations or access to original D-drive indexes. Tests use mocked APIs. Development caches/temp/logs stay on E via scripts/dev-env.ps1.

## Verification
- targeted-red.log: 22 failed / 7 passed (29), before production changes.
- targeted-green-1.log: 4 failed / 25 passed; fixture issues identified (accessible-label whitespace and required search-tree limits), then corrected.
- targeted-red-2.log: 1 failed / 30 passed (31); new regression proves opening history blocked pending saved-search restoration.
- targeted-green-2.log: 31 passed (LibraryNavigator: 13; App.library-usability: 18).
- typecheck-1.log: npm.cmd run typecheck, exit 0.
- full-frontend-1.log: npm.cmd run test:run -- --maxWorkers=2; 43 files / 839 tests passed, exit 0, 91.55 seconds. Ten jsdom HTMLMediaElement.pause() not-implemented messages remain; no failing tests and no real playback claim.
- Targeted runs also used --maxWorkers=2. All test sessions completed; no running test session remains.
- Drawer layout evidence is a DOM/stylesheet assertion, not native visual acceptance.

## Changed files (project-relative; 20 total)
Production (7):
- desktop/src/App.tsx
- desktop/src/LibraryNavigator.tsx
- desktop/src/contracts.ts
- desktop/src/SearchTree.tsx
- desktop/src/SearchHistoryDrawer.tsx (new)
- desktop/src/category-language.ts (new)
- desktop/src/styles/workbench.css

Tests/harness (13; 27 new cases, existing assertions retained):
- desktop/src/LibraryNavigator.test.tsx
- desktop/src/App.library-usability.test.tsx (new)
- desktop/src/test/render-with-history.tsx (new; explicit history-open helper, no global setup change)
- desktop/src/App.search-tree.test.tsx
- desktop/src/App.result-columns.test.tsx
- desktop/src/App.result-columns.review.test.tsx
- desktop/src/App.result-columns-performance.test.tsx
- desktop/src/App.retrieval.test.tsx
- desktop/src/SearchWorkflow.test.tsx
- desktop/src/search-tree-review.test.tsx
- desktop/src/search-tree-pagination.test.tsx
- desktop/src/RequestSchedulingReview.test.tsx
- desktop/src/retrieval-review.test.tsx

The ten existing App integration suites only replace their render import with the explicit history-open helper, retaining the original save/restore/delete/scope/lifetime assertions under the new collapsed default. This record and the six log files are additional owned verification artifacts.

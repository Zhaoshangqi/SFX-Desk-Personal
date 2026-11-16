# Library controls v29

## Deployment

Both project launchers now target `F:/SFX-Desk-Personal/app-library-controls-v29/SFX Desk Personal.exe`. The sidecar still selects `F:/SFX-Desk-Personal/data`. The older F application remains available in `F:/SFX-Desk-Personal/app`; no current application was closed or replaced in place. Normal exit and relaunch through the project launcher activates v29. The E rollback data remains unchanged.

Launcher backups: `.cache/library-controls-v29-launcher-backup`. Package manifest: `.cache/library-controls-v29-manifest.json` (388 final file hashes; copy evidence and six verified model-seed entries). New-path prepared models were rebound only after verified copying and validation of the original prepared bindings.

## Behavior

- Cancel is available for running, pausing and paused scans. It preserves completed metadata/vector work and does not start other jobs.
- Removing a library requires an inline second confirmation. The confirmation explains loss of that library's catalog, vectors, workspace association and material favorites/tags/playlist links. Original audio is not deleted; search history and descriptions are retained.
- Removal runs in the serialized query lane and holds the index control lock. It cooperatively cancels and waits for a matching live index thread. If still alive after five seconds, the library is not deleted; retry after it stops. Other libraries' scans are not cancelled.
- Catalog deletion and workspace updates commit together. Empty active workspaces remain empty rather than silently widening to all libraries. Managed vector files and six explicitly allowlisted import artifacts are removed only after path/reparse guards. No source-root recursion occurs.
- Locked or foreign cache files are not force-deleted. Bounded transactional cleanup receipts preserve retry information; startup retries unfinished cleanup before loading query caches. A re-created library identity blocks stale cleanup. Metadata/index caches refresh through revision guards; ANN-owned mappings are released before removal.
- UI refresh clears obsolete selected results and audition state, reloads workspaces/status/organization, and refreshes the current browse only if the column, focus, search revision and latest workspace still belong to that operation. Late refreshes do not overwrite newer searches.

## Verification

- Initial TDD: four missing-backend tests and two missing-button tests failed as expected before implementation.
- `.cache/library-removal-release-tests.log`: 10 backend feature/safety tests passed (including live cancellation, atomic failure, actual original-file preservation, foreign paths, ANN mappings, deferred cleanup and bounded receipts).
- `.cache/library-ui-release-tests.log`: 135 frontend tests passed across index panel, App index jobs, workspaces and status; TypeScript check passed.
- Worker and frontend/Rust release builds succeeded. Rust reported a linker warning, not a build failure.
- `.cache/packaged-library-removal-3ad27802/report.json`: actual F packaged worker passed the synthetic-library cancellation/removal/workspace/browse test, preserved test audio bytes and exited normally with code 0. No real libraries were scanned or removed. This is automated API/React acceptance, not native UI visual acceptance or a GPU inference benchmark.
- Read-only independent review identified and then rechecked receipt size, ANN mapping retention, import artifact cleanup and stale UI refresh concerns. No remaining concrete blocker was reported for the reviewed fixes.

## Broader regression limits

The extended backend run (`.cache/library-removal-regression.log`) passed 82 tests and failed three pre-existing expectation mismatches: workspace capability equality excludes the already-existing `progressiveSearch` capability; two relocation tests assume tiny matrices are memmaps with `.filename`, whereas the current vector cache loads matrices <=1 MiB into ndarrays. These unrelated assertions were not changed. Do not report the extended suite as entirely passing.

The first worker build was blocked by the native-math DLL being held by concurrent tests; rebuilding after tests exited succeeded. The first packaged diagnostic used the fixture's parent instead of its actual `data` directory, failed to open the test database, and was corrected. Both failed diagnostic logs are retained. Final acceptance uses the correct isolated test profile.

## Remaining boundaries

Cancellation is cooperative, so a native decoder/GPU call already in progress may need to finish before stopping. Cleanup failures report a warning and retain retry receipts; unknown files in managed directories are deliberately preserved. Database pages freed by deletion are reusable by SQLite, not automatically vacuumed. Old saved result snapshots referencing removed materials may require a fresh search rather than silently replacing their contents.

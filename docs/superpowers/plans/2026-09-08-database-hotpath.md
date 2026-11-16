# R2B database hot path and status ownership

This is one increment of the approved full-fidelity R0-R9 plan, not a reduction of its 57-feature scope. No desktop, clipboard, DAW, original installation or original index operations are permitted. Use existing E-drive toolchains only; no installs or live executable replacement.

## Evidence and design

Native `db::open_database` currently runs both schema scripts on every connection. Every library poll therefore reaches migration writes. Python `desktop_store.connect` does not migrate, and native library counts are stored columns, not repeated table counts. Do not optimize imaginary work.

Keep `open_database` as the explicit startup/bootstrap entry for compatibility; introduce `open_existing_database` for ordinary commands and the post-startup library lookup. Ordinary connections must not create directories/files, repair schema, run DDL, or request a WAL mode transition. Validate supported schema and retain foreign keys, busy timeout and connection-local synchronous settings. Startup preserves idempotent migrations and fails closed on unsupported future databases; execute migration scripts atomically. No schema-version bump or Python runtime change is required.

Status initialization and polling share an owned controller. Check ownership after each await; serialize cycles and coordinate manual refresh so an older poll cannot overwrite a newer refresh. Fetch startup library metadata once, while preserving initial browse, legacy APIs without Worker requests, periodic freshness, and scan/import refresh. Facets are startup/manual data, not a periodic full aggregation. Do not change search cancellation, preview/drag gestures, or SoundSeeker detection.

## Steps

1. **completed — Capture native timing.** Parent owns `desktop/src-tauri/examples/database_hotpath.rs` and benchmark receipts. Cloned the existing personal QA SQLite database into a fresh E-drive cache folder: 157738 available files, 157518 active vectors. `.cache/db-hotpath-before.json` measures the actual production open/list calls with 20 ordinary and 20 held-writer samples. Compare the same build profile and catalog after edits; these are database-stage timings, not whole-search p95.
2. **completed — Split connections and consolidate status.** Added existing-only native connections and blocking-pool library/search helpers, preserving explicit startup migrations. Added an owned serialized frontend status controller with shared initial metadata. Native targeted and frontend tests demonstrated the original failures and now pass. Corrections from review are implemented: dirty facets retry without another scan, initial browse survives a failed/superseded metadata read, and rejected future WAL files are not checkpointed on close. Accepted connections restore their normal checkpoint behavior.
3. **completed — Review and verify complete increment.** Both independent reviews are green, including 22 unchanged frontend reviewer cases and 6 native adversarial cases. Parent full frontend 246 tests/build and native 164 tests (3 explicit ignored) pass. Final real-scale database measurement is `.cache/db-hotpath-after-final.json`: ordinary median 2.0567 ms, held-writer median 1.8012 ms with all 20 reads returning while the writer remains active. These are not whole-search timings. New side-by-side candidate `database-status-20260908-1831` builds successfully; unchanged Python source/Worker hashes justify reuse. `reports/packaged-worker-2026-09-08-183258.json` proves headless model/clip/EOF acceptance, plus native compatibility with a fresh backup of that Worker database. See `../../verification/2026-09-08-database-hotpath.md` for exact hashes and limits; full goal remains active.

## Acceptance

- Existing-library reads complete while an unrelated WAL writer remains active; no migration/creation on ordinary connection paths.
- Startup upgrades still work; rollback, invalid/future schema, foreign keys and existing database contents are covered.
- API replacement/unmount invalidates pending status work after every await; manual refresh is not overwritten by earlier polling; timers and error recovery remain bounded.
- Startup browse and legacy API behavior remain tested, with no duplicated initial library/health request chains.
- Full R2 remains in progress. Synchronous history persistence and the remaining R2-R9 features stay open in the master plan.

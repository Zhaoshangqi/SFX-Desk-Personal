# Persistent search tree — implementation and verification receipt

Status: **EXPERIMENTAL / NOT PROMOTED**. Functional package checks and final regressions passed, but measured browse/keyword responsiveness regressed. This is not a recommended release or complete-parity claim. Implementation plan: `../superpowers/plans/2026-09-08-persistent-search-tree.md`. Full R2 remains in progress, R3–R9 and all 57 feature gates remain required.

## Evidence and intended behavior

The bounded original audit (`2026-09-08-search-tree-original-audit.md`) reverified the original executable, manifest and 26 decoded resource hashes. It proves live hierarchical result reuse, selection/view restoration, deletion and multiple-column behavior. It does **not** prove cross-restart durable full-tree results. Separate saved searches submit query/name; partial history IDs are not full ordered snapshots. The original frontend/native adapter difference in refinement is static evidence only; native guarantees remain unknown.

Our increment independently adds durable complete ordered result snapshots, executed conditions, strict parent bindings and view state. This is a reliability enhancement, not evidence that the original uses this storage architecture. Multiple columns and special original audio-node deletion behavior are not implemented by this increment; remaining parity work retains them. Strict scope validation and safe subtree deletion are intentional, not an attempt to reproduce a possible original defect.

Catalog identities are per-member ID/library/path/size/modified-time signatures, captured in the accepted search read transaction and revalidated at save/restore. They are not hashes of user audio contents. Changed/deleted/rebound members must fail before restoration; added catalog members cannot enter a saved snapshot. Page hydration can still show current descriptive/favorite/availability metadata.

The UI must distinguish queued/failed/saved state and retry storage separately from inference. Restoring conditions alone must not be labeled restoring results. Restart, expiry, capacity, corruption and lost acknowledgments require dedicated checks. No inference or root history write is allowed during exact snapshot restore.

## Test-first evidence

- `.cache/search-tree-parent-red.log`: parent integration first test genuinely fails on absent `DesktopService.save_search_node`, 8.96 seconds. Fixture/module loading succeeded; this is product RED.
- `tests/test_search_tree_integration_review.py`: parent-owned restart, exact rows, full-scope refinement, empty scopes, changed off-page identities, search-to-save rebinding, duplicate/expired receipts, false parents, mixed parameters, deletion and source-catalog preservation checks. Final GREEN is included in the 630-case parent regression.
- `.cache/search-tree-packaged-baseline-red.log`: previous actual candidate Worker successfully opens the synthetic 37-member fixture and performs keyword search, then rejects `save_search_node` as unknown. Receipt `.cache/search-tree-verifier-cea22b04-b37b-4628-a038-2bf18f6c9b36/report.json` is correctly `passed:false`; its sole owned hidden process exits through failure cleanup (exit 1), reader stopped. This is a baseline probe, not a candidate acceptance.
- An earlier verifier-fixture setup lacked the native bootstrap schema; it failed before launching any Worker. The fixture was corrected to initialize migration 0001 before Python schema initialization. That setup error is not product RED.

## Owned verification tools

- `scripts/verify_packaged_search_tree.py`: new isolated metadata-only catalog, unavailable models/decoder, save/retry/view state, normal EOF, new Worker restore/page/refine, subtree deletion and a third restart; checks catalog and root history preservation. Bounded response waits and owned-process cleanup; report only passes after all three readers/processes exit normally.
- `scripts/benchmark_search_tree_catalog.py`: sequential previous/new packaged Workers with separate readonly-backup copies of an existing owned QA catalog, 20–30 warm repetitions per browse/keyword case, exact first-page/count comparison, median/p95 wall/service times. Does not claim full-ranking equality, inference performance, indexing concurrency, original comparison, or controlled background load.
- Real packaged restart, catalog samples and final parent backend regression completed. The measured slowdown prevents promotion regardless of functional success. No old or live package has been overwritten.

## Interim integrated evidence

- Native tests: 166 passed, 3 explicitly ignored fixtures; `.cache/search-tree-native.log`. All 20 native Rust/SQL file hashes remain equal to `.cache/search-tree-native-before.json`.
- Parent-owned Python Worker protocol: `.cache/search-tree-verifier-86d352b1-a746-44b1-a853-d6207eca8b03/report.json`, three normal-EOF hidden Workers, 37 complete keyword rows, durable retry/view/restore/page/refinement/deletion, empty models/decoder directory and unchanged catalog/root history. This predates the final read-lock correction and is not packaged-release acceptance.
- Parent full frontend after pagination fix: `.cache/search-tree-pagination-parent-final.log`, 629 passed across 34 files, 30.27 s, `--maxWorkers=4`. An earlier unrestricted run timed out one existing reference playback test at 5,119 ms against its 5,000-ms limit; no assertion or timeout was loosened. The owner also has full 629 and the independent original 33-case review passes on hash-verified sources.
- Parent found and corrected the design path that used a whole durable restore for every next page; live paging now retains `session_id`. Explicit tree restore still verifies complete saved membership. The first 96-file manifest is therefore a pre-pagination baseline, not final release evidence.
- Parent backend combined run stopped at 65 passed / 1 failed (272.68 s) on a real short database-lock regression in ordinary search. The new read-only helper's 250-ms wait had replaced the original connection behavior. The correction acquires a read snapshot with cancellable short busy slices and a 30-second overall deadline, never replaying the query body. Independent final lock/storage/concurrency review passes 35 tests on unchanged production hashes. The final parent 30-file suite passes 630 tests in 2,750.07 seconds, exit 0, log `.cache/search-tree-readlock-parent-final.log`; its longest recorded durations are fixture setup, not per-query latency. No partial/baseline test count is promoted to final GREEN.
- `verify_packaged_worker.py` additionally saves an actual CLAP semantic result and calls `verify_tree_model_free_restart.py` after normal shutdown. The new actual package passes this check: its second Worker has an empty model/decoder directory, restores exact ordered IDs/scores/diagnostics, and pages through the live token without recalculating CLAP. Delivered clip/reference-preview files survive both exits. Report `reports/packaged-worker-2026-09-09-004050.json`.

## Built package and protocol receipts

Experimental package: `portable-candidates/search-tree-reviewed-20260909-01/SFX Desk Personal`. App SHA256 `e90e2296c4a272c6753bc0a31d2617689ce9062ab3a3314fbd505ecc1e5a7497`; freshly rebuilt Worker SHA256 `3f3b99db4f6381e257888a8b7633890d82cd11829056d3820a1ad966d3db7a72`. Final manifest `reports/search-tree-reviewed-source-manifest-2026-09-09.json` covers 96 production/configuration files and supersedes the pre-pagination manifest. No `SkipWorker` build or live-package replacement.

- `reports/packaged-search-tree-2026-09-09.json`: three normal-EOF packaged Workers, 37 complete ordered rows, saved view state, duplicate receipts, restart with no models, live paging, full-parent refinement, durable subtree deletion, unchanged catalog and no additional root history.
- `reports/packaged-search-tree-history-2026-09-09.json`: ten owned hidden Workers exercise committed/lost-response/failed/retry/automatic/manual policy history. Four deliberately killed fixture processes test crash recovery; all ten exit and readers stop. These are not user processes.
- `reports/packaged-worker-2026-09-09-004050.json`: actual CLAP/UCS/translation, retrieval policy, external reference preparation/preview, cancellation, organization/backup/render and exact clip checks. A mono 48-kHz clip contains exactly source frames 12,000–35,999; the uploaded stereo preview is sample-exact. Synthetic fixtures and file bytes do not prove listening quality or real DAW reception.

## Performance gate failed — do not promote

`reports/search-tree-catalog-2026-09-09.json` compares the previous `reference-input-reviewed-20260908-2250` Worker with this Worker on two separate backups of the owned 157,738-row QA catalog. Each case has one warm-up plus 20 repetitions. All first-page records/order/scores and complete counts match, and both Workers exit normally. The report's `passed:true` covers these correctness/lifecycle assertions, **not** a latency threshold.

| Query | Count | Previous median / p95 ms | New median / p95 ms |
|---|---:|---:|---:|
| Browse | 157,738 | 333.7 / 597.8 | 1,614.9 / 1,631.4 |
| metal | 29,145 | 474.3 / 616.4 | 699.8 / 901.0 |
| door | 7,374 | 299.1 / 520.4 | 334.6 / 449.9 |
| wind | 6,220 | 298.2 / 517.7 | 331.4 / 540.8 |
| boom | 157,738 | 4,951.8 / 7,201.1 | 3,945.9 / 5,592.3 |

A single candidate save/search overlap returned the keyword before save (1,974.6 / 2,527.2 ms), with the full 157,738-member scope saved and keyword results unchanged. This proves operation ordering in that sample, not acceptable concurrency latency. Packages ran sequentially with uncontrolled host load; there was no model inference, active scanning, source-audio I/O, original SoundSeeker timing, or human relevance comparison. Do not use the faster `boom` sample to hide the browse/metal regression.

`reports/search-tree-catalog-profile-2026-09-09.json` and `scripts/profile_search_tree_catalog.py` reproduce roughly 1.62-second warm browse in a separate source process with an empty model directory. The instrumented search is 2.539 seconds, of which identity capture accounts for 1.774 seconds; cProfile overhead means these are attribution, not release latency. The extra complete-member SQL decoding/signature pass is the main measured cost. Further work must remove redundant first-screen work while preserving the original search-to-save identity and full-scope guarantees; simply skipping signatures, saving only Top-K, or weakening restoration is not an acceptable fix.

## Boundaries and remaining acceptance

Final readback: `reports/search-tree-acceptance-2026-09-09.json` and `.cache/search-tree-final-readback.json`. All 96 production/configuration files match the build manifest; 34 backend and 20 native source hashes match their pre-test receipts; all six preserved historical App/Worker hashes remain unchanged. New package hashes match the model/history/catalog receipts. The exact clip and stereo preview still exist after Worker shutdown, and the preview hash remains exact. The candidate has no default `data` directory, so no test catalog or old index was silently installed into it. Functional acceptance is explicitly separate from `performanceGatePassed:false`; README retains the previous preview candidate.

All source edits, tests, generated databases, caches and eventual candidate stay on E:. No GUI/browser/desktop control, original app/REAPER launch, clipboard/OLE/native drag trial, dependency installation, original-index writes or source-audio modification. Original resources are read-only audit evidence and are not included as implementation code or package UI assets.

True OS input/output drag, physical-device listening, waveform interaction feel, DAW reception, visual layout, human relevance and same-machine original responsiveness are still unpassed manual gates. Automated tests or this increment cannot complete the full goal.

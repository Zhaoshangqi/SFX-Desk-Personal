# Browse catalog read — current evidence

Status: **accepted increment preview only**. This is the R2B increment described by `../superpowers/plans/2026-09-09-browse-catalog-read.md`, not a reduced replacement for the full R0–R9 / 57-row goal. Candidate0445 is the current README preview; accepted0400 and all prior packages remain unchanged. No GUI/browser/DAW/original executable was launched, and original installation/index/audio remain read-only. No installation or C: cache setup occurred.

## Current-source baseline

`reports/search-benchmark-2026-09-09-041303.json`, label `owned-0400-before-browse-read`: 157738 available files, 157518 active mapped vectors, 183 calls, normal command exit0, no warning samples. Sequential new Python process per mode, existing isolated QA database, owned read-only matrices, normal model verification and history persistence. Models, OS pages, device load and earlier profiling can already be warm; “process-cold” is not OS/disk cold. This is service timing, not a native-window or original-product comparison.

| Family | Different warm queries median / p95 | Repeated query median / p95 | Snapshot page median |
|---|---|---|---|
| Keyword | 162.869 / 325.591ms | See complete JSON | 5.635ms |
| English semantic | 883.089 / 1103.736ms | 326.563 / 553.393ms | 12.498ms |
| Chinese hybrid | 1265.485 / 1659.141ms | 335.742 / 556.035ms | 13.660ms |

Each warm/repeat/page bucket has 20 samples; each mode has one process-first call. Full snapshot bytes and returned first50 records are recorded. These query families do not cover root empty browse or all filter/scope/concurrency combinations; the planned root-browse comparison and vetted scope matrix are separate gates.

## Root-cause attribution

`reports/search-profile-owned-keyword-before-2026-09-09.json`: warm empty browse 889.432ms under cProfile, including 307.686ms sorting-field dict update / batched SQL cursor consumption, 154.089ms snapshot construction, 120.811ms sort and 103.213ms identity capture. Current code reads all eligible IDs and then re-reads required sort fields in 500-ID batches (316 for 157738 rows). The profile's connection observer no longer observes the separate `catalog_read` alias, so empty `sqlPlans` is not proof of absent SQL; the source and structural trace tests establish query count.

`reports/search-profile-owned-semantic-before-2026-09-09.json`: warm distinct text ONNX calls cost 567.629–593.276ms; this browse optimization does not remove model inference. That profiler's legacy `token-page` label actually submits a within-session refinement, not plain token pagination, and must not be quoted as paging latency. Early profiled calls have large page-read/model-verification costs; no inference that all cold delay is redundant SQL is made.

The selected change reads required sort fields alongside candidates only for **root empty name/default/duration browse**, in the same pinned SQLite transaction. Query-bearing searches and narrow parent scopes retain lazy matched-only metadata. Python casefold/ID tie breaking, duration unknown-last, complete membership, identity validation, cancellation/publication, snapshots and existing result scores remain required.

## Validation method

New `tests/test_browse_catalog_read.py` covers the single-read structural requirement, Unicode/ties/missing duration, filters and fresh availability, narrow parent scoping, random-sort projection, bounded-fetch cancellation, and old snapshot ordering after display-name changes. Existing complete-sort/paging/identity/scope/cancellation suites remain unchanged. Test setup on E: showed intermittent SQLite schema-creation waits; a bounded diagnostic located fixture `executescript`, and a standalone schema creation completed in12.349s. The original test process showed progressing per-case directories; it was not restarted merely because buffered output was quiet.

Full-result package comparisons, final regressions and source/package identities below now support this bounded increment. All remaining R2/R3–R9/manual gates stay open; no acceptance row is promoted to manual pass.

## Paired package evidence

`reports/browse-read-paired-2026-09-09.json` passes, with both owned Workers exiting normally. Baseline0400 and candidate0445 are separate cloned QA databases; no original-app launch or model inference. Six families each have one first call and20 alternating-order repeated calls per Worker. Full initial snapshots are walked through the API in200-row pages and compared by ordered IDs and all hydrated row values/scores, including the empty end page. Timed requests use50 returned rows; verification outside timers warms the catalog. Stable diagnostics are compared on initial and repeated calls. Repeated tails are **not** all revisited; the v2 report labels that boundary explicitly.

| Case | Old / new warm median | Old / new warm p95 |
|---|---|---|
| Default name browse | 636.150 / 465.250ms | 655.718 / 481.158ms |
| Duration browse | 1458.856 / 1199.957ms | 1479.938 / 1264.822ms |
| metal | 431.948 / 443.214ms | See complete JSON |
| door | 253.891 / 243.618ms | See complete JSON |
| wind | 239.913 / 244.208ms | See complete JSON |
| boom | 1775.758 / 1792.938ms | See complete JSON |

The intended browse paths improve about27% and18% in this paired sample; unchanged keyword paths do not show a general speedup, and their small positive/negative differences are retained rather than discarded. No claim of all-search acceleration, OS-cold performance, native GUI latency, AI-quality parity or original-product timing equality follows.

## Real guarded scope matrix

The first fresh-process harness run failed safely before service startup: the new schema6 preflight imported ONNX dependencies before the local Windows-version import guard. The audit hook blocked a `cmd/ver` probe, rather than allowing a process. `reports/search-scopes-2026-09-08-205932-205158-48312.json` retains this failure. The shared local-version context now wraps both preflight and later service imports, derives its values from `sys.getwindowsversion`, and retains the no-process audit. A targeted regression failed then passed; the broader harness68 and page-proof12 tests had already passed in the parent run.

The corrected fresh-process run `reports/search-scopes-2026-09-08-210333-702357-43824.json` passes with321 recorded calls: all seven warm families covered,100 fail-closed rejection cases,64 excluded setup calls, and the remaining first-use/warm calls. Catalog/schema/identity/FTS inputs, source files and read-only vector statistics are unchanged; all four history drains are clean and reference receipts committed. This uses current Python source with strict guards, not the packaged/native owner queue, and has no text/audio model inference.

Warm median/p95: combined filters47.526/70.857ms; indexed audio reference385.680/698.383ms; path filters428.670/589.735ms; pagination11.998/12.234ms; nonempty refinement28.240/76.338ms; keyword refinement117.935/169.286ms; disjoint empty refinement517.697/565.017ms. Empty refinement still pays full-parent validation and is not claimed to be instantaneous. Warm family hashes cover full snapshots, including cases beyond the parent's one visible row; no fallback to global search is permitted.

## Regression status

New browse tests:31 passed in867.58s, plus the added independent-review ID-only-scan guard1 passed in49.39s; the latter exercises all3 modes and3 sort choices. Existing search/sort/locking/publication/cancellation regressions:36 passed in636.69s. The final current harness/page-proof suite, including the import regression, passes81 tests in68.88s; earlier overlapping80/1 runs are not added again. Logs: `.cache/browse-catalog-read-green.log`, `.cache/browse-catalog-read-review-guard.log`, `.cache/browse-search-regressions.log`, `.cache/browse-benchmark-guards-accepted.log`.

## Package identity and remaining gates

Fresh App and Worker built without SkipWorker into `portable-candidates/browse-read-20260909-0445/SFX Desk Personal/`. Strict TypeScript/Vite and Rust release builds pass. The only production edit from0400 is `src/sfx_model_kit/desktop_service.py`; native/frontend production sources are unchanged, and their complete test suites were not rerun in this increment. Their prior results remain scoped to0400 rather than presented as fresh0445 tests.

- App SHA256: `09cad36be933508ce3ba88a5ecc796640cc07d0af4118107d0527abddf2dcaee`.
- Worker SHA256: `833f45169e5e6f7579b12e4876fe9e2d8a73197772f51f72903d1103e806f46e`.
- Source/build/test manifest: `reports/browse-read-source-manifest-2026-09-09.json`,254 files; package manifest: `reports/browse-read-package-manifest-2026-09-09.json`,297 files.
- Actual new Worker receipt: `reports/packaged-worker-2026-09-09-050932.json`, normal exit0; schema6, owner capability1, both owners returned, CLAP/UCS/index/filter/reference checks, exact cropped samples with source unchanged, and model-free tree restart preserving ordered IDs/scores/diagnostics/live page. Delivered crop and reference preview remain after Worker exit.
- Consolidated acceptance: `reports/browse-read-acceptance-2026-09-09.json`. The new package default `data/` remains absent; old0400 App/Worker hashes remain unchanged. No shared writable original index or source audio is used.

This is production progress, not all-feature, original-product quality/performance or native drag acceptance. R2 stays in_progress; R3–R9 and all57 rows retain their scope. Remaining work includes full original-parameter/quality evidence, cold/warm concurrency and end-to-end latency, remaining media/device/organization/effect/settings behavior, and actual GUI/REAPER receive/reopen/listening checks. No GUI, clipboard, OLE or DAW testing was performed.

# Exact response v15

## Implemented slice

This iteration follows the user-approved order: scope reuse and snapshot identity lookup first. Ranking, normalization, model weights, result counts and durable history contracts are unchanged. Preview audition, event push, native UI timing and cold Chinese-query testing are deferred rather than represented as completed.

`ScopeCache` retains one immutable set of eligible-to-filter catalog IDs, before primary eligibility/reference/parent exclusions. It binds the original database file identity, pinned trusted schema/search revision and exact SQL/filter parameters. Favorites, tags and playlists bypass it because their changes are outside this catalog token. Returned sets are independent. The cap is 500k IDs/64 MiB conservatively charged; oversize/untrusted/replaced catalogs safely use SQL. This avoids a repeated full ID query, not all O(N) work, and initial fills remain necessary.

Identity capture sorts large request IDs for binary lookup, then restores their original ranked positions. It does not sort results, change member signatures, bypass validation or alter snapshot bytes. Cold missing signatures still use the authoritative capture path.

## Tests and profiling

- Before-change cProfile: `.cache/v15-before.prof`, `.cache/v15-before.log`. Scope ID SQL/set construction and random-order identity searchsorted are concrete observed costs. Profiling overhead means these timings are not end-user latency.
- New identity test failed before implementation; scope module test initially failed import. Initial complete red suite: 1 failed/42 passed, proving the unsorted-probe regression.
- Final backend suite: 103 passed (`.cache/v15-regression-final.log`): scope invalidation/capacity/cross-database/replacement/cancellation/clear, identity caching/independent correctness, service, sessions, progressive contract and restart integration.
- Initial fixture setup used many autocommitted schema DDL operations and triggered diagnostic timeouts; scope test setup now creates the same schema in memory then backs up once, without changing production durability. An exploratory in-flight-clear test incorrectly reentered a non-reentrant lock on every checkpoint; its test callback was narrowed to a single pre-publication clear. The previous owned test run was interrupted, not counted as passing.

## Real isolated comparison

Driver `scripts/benchmark_exact_response.py` executes the same saved-English-embedding service experiment with either current code or the v14 packaged DesktopService/IdentityCache code objects. Both use the remaining current unchanged dependencies, isolated 238k catalog, existing ANN artifacts and restart caches. This is an ABBA comparison of the changed backend paths, not complete installed-app timing, cold OS, model inference or Chinese translation. All 16 complete snapshots match the saved oracle byte for byte; history drains pass.

- Baseline A: `.cache/progressive-first-page-6c4091fa/report.json`; warm mean total 879 ms, scope 159 ms, snapshot 268 ms.
- Current A: `.cache/progressive-first-page-d14c2f03/report.json`; warm mean total 3657 ms despite scope 38 ms and snapshot 139 ms. Do not omit this outlier run: history waits were 1.53–2.65 s and page 0.21–3.65 s across calls.
- Current B: `.cache/progressive-first-page-a9d96124/report.json`; warm mean total 604 ms, scope 39 ms, snapshot 141 ms.
- Baseline B: `.cache/progressive-first-page-56820b0d/report.json`; warm mean total 919 ms, scope 167 ms, snapshot 252 ms.

Watchdog records for current A locate waits in `SearchHistory._journal` (SQLite write/commit) and `catalog_read` opening the page catalog. Trace IDs `233eb2eb3b5246dfbf2c1811205fbd22` and `de6f6e8a13874dc686157473bcff67a4`. Other fixture schema work was running concurrently, but the evidence does not prove a specific OS/storage/antivirus cause. There is no blanket claim of improved tail latency or all stalls fixed. The repeatable gain is in the two measured computational phases.

## Release

After fixture tests and build activity completed, a sequential baseline/current repeat also passed all eight full snapshot parity checks. Baseline `.cache/progressive-first-page-29251c3d/report.json`: warm complete mean 868 ms, provisional mean 238 ms. Current `.cache/progressive-first-page-57e5bf09/report.json`: warm complete mean 602 ms, provisional mean 116 ms. First calls were 1274 vs 1394 ms, so this is NOT a first-query improvement. Only two English descriptions/three warm calls per process are measured; OS and unrelated machine activity remain uncontrolled. All six comparison processes together passed 24 full snapshot parity checks, including the slow run.

Candidate `portable-candidates/exact-response-20260922-v15/SFX Desk Personal` passed package gates; both official launchers now target it. Existing production app, source indexes/audio and model files remain untouched. v14 rollback and both old launcher copies under `.cache/v15-release` are retained; no running application was restarted.

- Frozen-source parity: 21 modules, `.cache/v15-package-parity.log`.
- Native ANN/progressive and exact first-page parity: `.cache/progressive-package-qa-9861019f08/report.json`, 4999 exact results, normal EOF/exit 0.
- Three-process durable history/restart: `.cache/search-tree-verifier-0f2d4c17-db81-42df-bd9e-b3b331fcf4f9/report.json`, passed.
- Actual CUDA audio vectors/UCS, corrupt-file skip, semantic search and exit 0: `.cache/gpu-worker-qa-1b611a8e33/report.json`, passed.
- SHA256 manifest: `.cache/v15-release/manifest.json`, 379 files.
- Worker SHA256: `32A6BB96D8764C23102E654A3C510CBB2164339BEE59256FBC20460449EB4294`.
- Unchanged desktop SHA256: `0BBC86380BE22275EF7F68F10FC2E5BFD89564149DF6655A677C7C12FB00BD9B`.
- Data-location sidecar SHA256: `45FB350885E2D28C6053DD9B4219744238B12BA0607865055675D7EF78001520`.

These are isolated worker/source acceptance checks, not live native UI or audition acceptance. First-query latency and intermittent history/catalog storage waits remain open optimization work.

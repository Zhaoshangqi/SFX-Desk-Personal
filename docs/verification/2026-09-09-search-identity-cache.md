# Search identity cache — regression correction

Status: **incremental preview accepted, not full performance parity**. The original uncached tree package stays experimental/not promoted; the new cache-corrected `0145` preview has matching functional, package and paired-sample evidence. First-query cost and a small warm browse overhead remain. Full R2, R3–R9 and all 57 parity requirements remain; no desktop or DAW control was performed.

## Why this changes

The prior real package regressed warm browse from 333.7 to 1,614.9 ms on an owned 157,738-row catalog. Its per-query full-member SQL/signature pass accounted for 1.774 of 2.539 instrumented seconds. Correct complete result persistence was not enough to approve that slowdown. Original evidence remains in `2026-09-08-persistent-search-tree.md` and its reports; no baseline is overwritten.

## Implemented contract

- Schema 6 introduces a separate random 16-byte identity revision, rotated transactionally on insertion, deletion and actual ID/library/path/size/mtime changes. A broad UPDATE trigger with an identity-only predicate also covers SQLite `rowid`, `_rowid_` and `oid` aliases, without invalidating for metadata/history writes.
- `search_identity.IdentityCache` retains immutable sorted NumPy IDs and exact existing v2 SHA256 signatures, bounded by 2,000,000 rows and 80 MiB of retained array payload. Full requested signatures are returned even when the retained cache cannot hold the scope; no Top-K truncation or silent eviction of search-tree ancestors.
- Every hit requires the same transaction's identity token and schema cookie, expected trigger/table DDL, exact migration sequence, required main identity columns, and exactly one valid singleton. Missing/modified/partial/future state falls back to the original real member reads and retires cached state; it never repairs schema from the query path.
- The schema cookie fences drop/mutate/recreate with an unchanged identity token. Cache publication uses a generation/epoch check; old readers, concurrent clear and interrupted work cannot relabel or publish mixed-generation bytes. SQL reads, hashing and NumPy merge remain outside the cache lock.
- Query capture, parent validation, durable save/restore and live paging share one service-owned cache. All original member bytes, strict scope and stored-payload corruption checks remain. Native startup/hot validation knows schema 6 and still validates schema-5 count tokens before an upgrade.

The cache is an acceleration mechanism, not authentication of hostile database rewriting. Supported coherent backup replacement must quiesce/restart the service; it does not cover manually forged revision tokens/schema cookies or copying a live WAL database file. Signatures still describe catalog identities, not source-audio content hashes.

SQLite connection-local `data_version` values are not compared across per-request connections; this follows the [official PRAGMA contract](https://www.sqlite.org/pragma.html#pragma_data_version). WAL consistency uses the caller's pinned read transaction, not a separately opened latest-state connection; see [SQLite isolation](https://www.sqlite.org/isolation.html).

## Actual RED and corrections

- `.cache/search-identity-cache-red.log`: 16 failures on current schema 5 and absent reusable cache API; collection/fixtures succeeded.
- The first service observation shim missed the directly imported capture function and chunk iterator, producing a false-green test. Replaced it with SQL tracing on both actual catalog-reader adapters. `.cache/search-identity-service-sql-red.log` then demonstrates six repeated member SELECTs; the final green service test forbids these actual queries rather than counting one alias.
- Independent design review identified rowid-alias and drop/recreate invalidation holes. Parent regressions additionally exposed trust-failure revival and clear-epoch publication. `.cache/search-identity-review-red.log`: six real failures, subsequently corrected.
- `.cache/search-identity-schema-gate-red.log`: four failures for partial/future migration or extra singleton state, subsequently corrected with bounded trust checks.
- `.cache/search-identity-native-red.log`: actual native startup rejects newly appended schema 6 while its head is still 5. Head, legacy-count validation and identity validation are now updated. Existing future-schema fixtures move from 6 to 7; preserved migration-fault tests still exercise their original earlier fault point.
- The first full native suite found one additional inline `cfg(test)` future-version fixture in `commands.rs`: inserting version 6 now collides with the real head, so the fixture failed before exercising rejection (111 passed / 1 fixture failure). Its future version is changed to 7 without changing the assertions or release command behavior. The first 97-file reviewed manifest and `0140` candidate predate this test-only adjustment and are not the final matching-source acceptance pair.

## Current evidence

- `.cache/search-identity-schema-green.log`: 90 passed in 3.34 seconds (32 cache/service and 58 catalog-status/migration cases).
- `.cache/search-identity-native-db.log`: 32 passed across actual native hotpath, hotpath review, new identity and migration targets. Includes legacy 1–5 upgrade, native alias/REPLACE/cascade invalidation, malformed state rejection and failed-v6 rollback. Some fixture setup is slow; no database latency is inferred from suite duration.
- `.cache/tree-catalog-profile-71e13545ee9742a19e5f48c7339432c7/report.json`: source process with no available models, first cold browse 1,694.6 ms, later warm samples around 600 ms; instrumented identity capture is 0.103 seconds instead of the prior 1.774 seconds. These are source-profile/host-load samples, not a controlled packaged comparison or original-app performance claim.
- `reports/search-identity-source-manifest-2026-09-09-pre-review.json`: historical 97-file production/configuration baseline, superseded by the final manifest after the inline future-version fixture correction. It is not the final release manifest.

## Final functional and binary evidence

- Parent broader backend: **171 passed**, 1,515.18 seconds, exit 0, `.cache/search-identity-backend-regression.log`. This is an 11-file targeted suite, not a claim to rerun every backend test. The earlier 90-case cache/catalog group overlaps its 32 cache tests; do not add overlapping totals.
- Independent adversarial review: **15 passed**, 8.01 seconds, seven before/after hashes match. Real WAL barriers cover old/new generation publication, same-token disjoint misses, clear/trust failure, coherent backup replacement, alias REPLACE, library cascade and eviction. See `2026-09-09-identity-cache-design-review.md`; no remaining correctness finding was reported.
- Final frontend: **629 passed across 34 files**, 50.78 seconds, exit 0, `.cache/search-identity-frontend-final.log`. No timeout or assertion was loosened; jsdom media warnings are not physical listening evidence.
- Final native: **172 passed, 3 explicitly ignored**, no failed target, exit 0, `.cache/search-identity-native-final.log`. This includes six new identity/migration tests and the existing native/paired-Worker checks; no real clipboard/OLE/DAW operation.
- Final source manifest: `reports/search-identity-final-source-manifest-2026-09-09.json`, 97 production/configuration hashes. Fresh full Worker and optimized native build, not `SkipWorker`; candidate `portable-candidates/identity-cache-reviewed-20260909-0145/SFX Desk Personal`.
- App SHA256: `436b91528af0eda412211ba0d2d370677ca66d7e9ab5d98e680d2579f6a075fb`. Worker SHA256: `57b8d6cd20431420b1728078f08d10d7bd6f3254adca0c55f0e7c8cce91da9b4`.
- `reports/packaged-worker-2026-09-09-015134.json`: actual schema 6, CLAP/UCS/translation, retrieval policy, external-reference preparation and sample-exact stereo audition, precise clip, cancellation/organization/backup/render checks. The second model-free Worker restores actual semantic IDs/scores/diagnostics without inference; clip/preview files survive both exits.
- `reports/packaged-identity-cache-tree-2026-09-09.json`: three normal-EOF Workers restore all 37 ordered members, view state and strict parent refinement, then durable subtree deletion; models unavailable and catalog/history unchanged.
- `reports/packaged-identity-cache-history-2026-09-09.json`: ten owned processes exercise crash/lost-response/failed/retry history and policy recovery; all exit with stopped readers. Four deliberate fixture kills are fault injection, not user processes.

## Measured latency and its limits

Both reports use separate read-only backups of the owned 157,738-row catalog and actual old `reference-input-reviewed-20260908-2250` versus new `0145` Workers. All checked first-page records/order/scores and complete counts match. This is not full real-catalog ranking verification, inference/scanning concurrency, human relevance or an original SoundSeeker comparison.

The first sequential run (`reports/identity-cache-catalog-sequential-2026-09-09.json`) has browse medians 340.1→624.8 ms and a candidate metal first request of 9,703.3 ms. Raw traces show step changes within both package runs. These values are retained, not discarded or relabeled as a code defect without attribution. One save/search overlap returns keyword before save at 439.4/698.6 ms and preserves all 157,738 saved members; one sample does not establish universal concurrency latency.

The follow-up (`reports/identity-cache-catalog-paired-2026-09-09.json`, `scripts/benchmark_identity_paired.py`) keeps both owned Workers alive and alternates query order in an ABBA-balanced sequence, 20 measurements per query/package, after the other suites finish. No parallel search requests are issued. Host load is still uncontrolled, so these are comparative samples rather than an SLA or proof that the environment caused every earlier tail.

| Query | Old / new first request ms | Old / new warm median ms | Old / new warm p95 ms |
|---|---:|---:|---:|
| Browse | 616.8 / 842.7 | 582.7 / 624.6 | 596.8 / 637.8 |
| metal | 973.8 / 436.8 | 429.9 / 434.7 | 659.3 / 481.4 |
| door | 278.0 / 225.2 | 255.5 / 245.3 | 290.5 / 321.0 |
| wind | 263.8 / 232.4 | 247.5 / 241.9 | 328.4 / 293.2 |
| boom | 1,663.1 / 1,697.4 | 1,823.6 / 1,781.8 | 1,943.7 / 1,990.6 |

The first request is after health/startup, not a controlled disk-cold/model-cold test. Warm browse retains about 42 ms / 7.2% overhead and first browse about 226 ms in this paired sample; the new guarantee is not cost-free. Keyword medians are close or somewhat lower, while door/boom p95 are slightly higher. The redundant repeated member-hash pass is removed by directly observed SQL tests and profiling. Accept this as an improved preview with complete persistent results, not as matching every old-version timing or completing the original performance goal. The previous preview and every historical package remain available.

## Remaining acceptance

Final source/package/export readback is recorded separately in `reports/identity-cache-acceptance-2026-09-09.json`. The preview defaults to its own empty data directory and does not inherit the old index; schema-6 data must not be handed back to schema-5 executables. Startup migration applies only to the selected owned personal data, never the original SoundSeeker database.

Readback completed: all 97 final source/configuration hashes match, the App/Worker hashes match all relevant actual-package receipts, eight historical binary hashes remain unchanged, and delivered clip/reference-preview files still exist after shutdown with sample/hash evidence preserved. The candidate has no default `data` directory populated by tests. `.cache/search-identity-final-readback.json` is a byte-identical copy of the durable acceptance receipt. No owned verification process remains intentionally running; no GUI or native DAW trial was performed. The disposition is `preview_increment_accepted`, with `fullGoalComplete:false` and `fullPerformanceParityProven:false`.

First-query latency, complete relevance/scanning-concurrency comparisons, original multiple result columns/independent active cursors/breadcrumb and sibling order/audio-node behavior, then R3–R9 remain. Real GUI, OS drag, DAW reception, listening and original same-machine responsiveness are unpassed manual gates. This increment does not complete the goal.

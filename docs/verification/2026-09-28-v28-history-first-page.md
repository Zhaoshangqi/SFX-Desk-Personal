# v28 first-page history receipt reuse

## Change and limits

The first search response now reuses its already durable history admission receipt instead of querying the history journal a second time. The journal write still completes before snapshot publication, with SQLite synchronous=FULL unchanged. Pagination and history-status requests continue to read live committed/failed status. Reused receipts are copied; no shared receipt mutation is introduced. Cancellation and admission failure behavior remain unchanged.

Optional SFX_SEARCH_DETAIL_TIMING=1 adds whitelisted inclusive detailsMs for page identity checks, material record reads and history receipt work. Default performance output is unchanged; these nested details must not be added to exclusive stagesMs totals. No query text is included in timing labels.

Ranking, models, exact search and close-to-exit behavior are unchanged. The owned model-buffer experiment is packaged but remains disabled by default (SFX_NATIVE_MAPPED_MODELS=0); it is not credited as a performance improvement.

## Source verification

- `.cache/history-first-page-red.log`: regression reproduces unwanted first-page receipt query.
- `.cache/history-first-page-tests.log`: 77 history, retry and cancellation tests passed.
- `.cache/history-details-red.log` and `.cache/history-details-tests.log`: diagnostic regression then 34 timing, watchdog and integration tests passed. Suites overlap; counts are not additive.
- `.cache/cold-prepared-3c490275/report.json`: four fresh-process full-result snapshot hashes match. First-page stages fall from 48.7–52.7 ms to 17.9–20.3 ms. Total script-entry-to-result times are mixed: baseline/new 3.164/2.883, 2.699/3.836, 2.904/2.915 and 3.065/2.836 seconds. OS caches are retained; these are not application-launch timings.
- `.cache/history-stall-receipt-baseline.json` and `.cache/history-stall-receipt-reuse.json`: deliberately injected 500 ms receipt-query delay, not naturally observed latency. Complete result hashes match; page time 545.167/18.849 ms, receipt detail 521.621/0.014 ms. Durable admission is still performed. This verifies avoidance of that wait, not general cold-search speed.
- `.cache/history-checkpoint-5e00ed78/report.json`: keeping a journal reader open did not consistently improve admission latency and was not adopted. Close/reopen durability checks are not power-loss testing.

## Actual packaged A/B

Owned workers, isolated real catalog, immediate first query with startup warmup disabled, no OS-cache flush or native GUI rendering. Original v27 and candidate v28 order is reversed between pairs. Mapped models are explicitly disabled in both. Source query caches are not prepopulated with these descriptions.

| First query / order | v27 launch to first | v28 launch to first | v28 new different query response | v28 repeat backend |
| --- | --- | --- | --- | --- |
| 沉重的铁门缓慢打开 / v27 first | 11.442 s | 3.458 s | 0.976 s | 0.379 s |
| 小雨落在木制屋顶上 / v28 first | 3.432 s | 5.326 s | 2.212 s | 0.344 s |

Evidence: `.cache/packaged-first-b3be3cc1/report.json`, `.cache/packaged-first-434c0a91/report.json`. New different queries are 玻璃瓶在地上滚动 and 靴子踩在碎石路上. Both pairs verify exact totals and first 200 IDs/order/scores for first and different queries; every worker exits 0. v28 process creation alone is 10–15 ms. Repeated timing is backend-only and cannot substitute for fresh-query response latency.

The slower reverse pair is retained, not dismissed. v28 first-page material reads took 880.143 ms, while history receipt reuse took 0.015 ms. That query's FTS query took 901.583 ms and model/translation stage 1.754 s. The baseline first pair also had 4.135 s keyword work and 1.113 s page work. These samples demonstrate variable catalog/FTS I/O plus model/translation cost, not uniform end-to-end improvement. They do not establish a storage or host-contention root cause by themselves. Mandatory durable history admission can still stall.

## Package gates

- `.cache/v28-history-build.log`: external-PKG worker build succeeded.
- All 31 critical source modules match the packaged worker. Original/prepared model hashes and six verification bindings validated.
- `.cache/progressive-package-qa-ff01a7687d/report.json`: exact/progressive/lifecycle checks pass with normal exit. Optional ANN compatibility checks in that script are not the retrieval used in the benchmarks.
- `.cache/gpu-worker-qa-2e4bf97b85/report.json`: real CUDA audio inference, two valid files completed, one corrupt file skipped, normal exit.

## Release and remaining work

v28 is an incremental first-page fix, not achievement of stable subsecond cold search. A revision-bound compact material-list projection is a candidate for investigating the measured page-read cost; it has not been implemented by this release. Translation/model initialization and uncached FTS reads also remain measurable costs.

Formal launchers select `portable-candidates/history-first-page-20260928-v28/SFX Desk Personal` after gates. The frontend executable and data-location sidecar match v27 byte-for-byte; `.cache/v28-release` contains old launchers and a SHA256 inventory. v27 is retained for rollback. This is a local-profile update, not a clean redistribution package. No user app was closed/restarted and no production catalog was scanned or rebuilt.

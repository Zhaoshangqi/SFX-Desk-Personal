# First unseen query after engine readiness

## Acceptance

User clarified that 300–400 ms applies to the first Search click after the application is open and ready, not process launch plus model loading. Startup must nevertheless be measured separately and not concealed. Exact ranking/scores and full shutdown remain requirements.

## Current packaged baseline

`scripts/measure_ready_search.py` starts an owned v28 worker against the isolated real catalog, waits for searchWarmup.state=ready, and measures first and repeated response delivery. All workers exit normally. No native GUI render measurement or OS-cache flush is performed.

`.cache/ready-search-0526c198/report.json`: launch to readiness 6.675 seconds. First/repeat response times:

| Query | First | Repeat | First material-row read |
| --- | --- | --- | --- |
| 细雨打在汽车玻璃上 | 1.897 s | 0.693 s | 516 ms |
| 木箱从楼梯上滚下来 | 2.424 s | 0.427 s | 1512 ms |
| 一支箭划过空气射中木板 | 2.409 s | 0.501 s | 1244 ms |
| 低沉的机器运转声 | 2.008 s | 0.475 s | 1106 ms |

First/repeat totals, first 200 IDs/order and score fields match. Current warmup does not eliminate arbitrary material-page reads. Translation (199–419 ms), text encoding (87–170 ms), exact vectors (98–233 ms) and fusion (99–110 ms) also remain visible. These costs mean merely displaying ready is not evidence of 400 ms latency.

## Rejected startup material-cache experiment

New MaterialRecordCache stores compressed list columns only, with 256 MiB / 500,000 row limits, pinned trusted search revision plus database identity checks, live favorite reads, isolated returned records, cancellation/close guards and SQL fallback. It is experimental and default OFF. Enable SFX_PREPARE_MATERIAL_RECORDS=1 only for explicit measurement.

`.cache/material-record-final-tests.log`: 27 tests pass. Initial broader run also exposed an existing test_search_startup fake-runtime contract mismatch (_text_restart missing); production runtime was not changed to hide it. The first new shadow-table test incorrectly used a query-only connection; corrected to an explicit writable pinned test transaction.

`.cache/cold-prepared-832b2b27/report.json`: alternating source-process comparisons, empty translation/text-query caches, no test-query precomputation; all four complete retained-result snapshot hashes match. Baseline/new first-query seconds: 1.126/0.720, 0.917/1.398, 1.299/1.150, 1.094/0.917. Both arms in these samples already had 21–32 ms page stages; they do not prove the 0.5–1.5 second disk stalls from the packaged sample were reproduced. The cache retains 106,221,875 bytes, but readiness costs 53.254 seconds initially and 12.738–13.553 seconds later, versus baseline 2.378–3.136 seconds. Rebuilding on every startup is not acceptable and is not promoted.

`.cache/cold-prepared-62e470d1/report.json`: model-buffer comparison remains mixed; mapped models remain default off as well.

## Outcome

No formal package, launcher, production catalog or running app was changed this turn. The code experiment and readiness benchmark are retained for follow-up, not advertised as a speed fix. A next design should prepare a revision-bound persistent list projection during ingestion, restore it without scanning all metadata on startup, and measure its invalidation/corruption/memory behavior. First-query translation/encoding still needs independent optimization. The 300–400 ms target is not achieved.

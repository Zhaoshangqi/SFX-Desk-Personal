# v27 exact-search preparation

## Change

Uncached Chinese search prepares active vector mappings alongside the existing text/model preparation. The preparation owns a separate catalog transaction, performs no scoring and is capped at 32 generations / 500,000 rows and the existing mapping-memory budget. Foreground search still checks matrix identity and mapping revisions. Exceptions preserve foreground fallback; close joins preparation before cache teardown. This release also includes the previously verified scope restart cache. Ranking, model weights and inference settings are unchanged; no background process survives exit.

## Source verification

- `.cache/vector-overlap-red.log`: two intended missing-API failures.
- `.cache/vector-overlap-final-tests.log`: 66 passed, including preparation budgets, revision changes, cancellation, scope persistence and service shutdown.
- The first regression attempt had two fake-runtime tests fail because the general test environment contains ORT 1.29.0, while the real native bridge is intentionally gated to 1.23.2. The tests now explicitly mock native availability; no production version gate or timeout was weakened. Real inference below uses the packaged 1.23.2 runtime.
- `.cache/cold-prepared-2019f5fb/report.json`: four fresh-process, empty-query-cache comparisons with alternating order; full retained-result snapshot hashes match. Vector stage falls from 480–502 ms to 152–164 ms. Script-entry-to-backend-result changes from 2.55–3.37 s to 2.30–2.74 s. OS caches retained; not native GUI timing.
- `.cache/cold-prepared-f3095637/report.json`: disabling ORT thread spinning produced mixed timings, so it remains a diagnostic-only experiment, not a production change.

## Packaged verification

Both packages use the same isolated real catalog, exact focused retrieval, new Chinese descriptions and disabled startup warmup. Query caches bind to distinct model paths. The table includes process creation and response delivery, but not native-window rendering or an OS cache flush.

| Query / order | v26 launch to first | v27 launch to first | v27 different new query | v27 repeat backend |
| --- | --- | --- | --- | --- |
| 清晨树林里的鸟鸣和风声 / v27 first | 3.859 s | 4.025 s | 1.384 s | 0.348 s |
| 远处沉闷的爆炸回声 / v26 first | 4.713 s | 3.039 s | 0.624 s | 0.456 s |

Evidence: `.cache/packaged-first-44751d67/report.json` and `.cache/packaged-first-0aecc8af/report.json`. Both verify exact totals and the first 200 IDs, order and scores for initial and different new queries; all workers exit 0. v27 process creation itself is 8–13 ms. The different new queries are 小溪流水撞击石头 and 皮革手套摩擦金属, respectively. The first pair has a slower v27 wall time and is deliberately retained: catalog page reads reached 0.66–0.68 s, despite its lower backend first-search total. Neither two pairs nor repeat timing establishes stable subsecond performance.

- `.cache/v27-vector-build.log`: external-PKG worker build succeeded.
- `.cache/v27-source-parity.log`: 31 critical packaged modules match current source.
- Copied original/prepared model hashes and all six installation verification bindings validated.
- `.cache/progressive-package-qa-663e770dbe/report.json`: progressive/exact/lifecycle checks passed, normal exit. Its optional ANN lane is a compatibility test, not the retrieval used in the timings.
- `.cache/gpu-worker-qa-a2cc6e0874/report.json`: CUDA audio provider, corrupt-file handling and exit checks passed.

## Remaining target

Stable subsecond cold search is NOT achieved. Remaining observed delays are model initialization, uncached translation and variable catalog/FTS/page I/O. Repeat results alone must not be advertised as first-search performance. A compact revision-bound list projection is a possible next experiment for cold page reads; it is not implemented or promised by this release.

## Release

Both formal launchers select `portable-candidates/vector-overlap-20260928-v27/SFX Desk Personal`. The frontend and data-location sidecar remain byte-identical to v26. `.cache/v27-release` retains a 388-file SHA256 inventory and old launchers. v26 remains available for rollback. This is a local-profile performance update, not a clean redistribution package. No user app was closed or restarted; the user must normally close and reopen to run the updated worker.

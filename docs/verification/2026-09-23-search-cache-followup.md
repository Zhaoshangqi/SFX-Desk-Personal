# Search cache and policy optimization (v18)

## Changes and correctness boundaries

- Runtime: when the text inference lock is occupied, a validated persistent embedding may return without waiting for lazy initialization/inference. The uncontended in-memory cache remains first, with no extra disk lookup. Misses retain serialization; model/tokenizer/policy identity, payload validation and cancellation remain enforced by TextEmbeddingRestart.
- Policy: large numeric score distributions use NumPy float64 median and deviation calculations. Pure standard-library policy remains the oracle and fallback for small/unsupported inputs. Threshold, counts, source row objects, duplicates and keyword retention remain unchanged. This does not replace full vector scoring with approximate retrieval.
- No thread-count increase: CPU-only inference experiments at 1/2/4/8 threads found no benefit from increasing the existing four threads.

## Tests

- `v18-cache-red.log`: held inference lock caused the valid persisted query to time out before the fix.
- `v18-policy-red.log`: new accelerated implementation absent before implementation.
- `v18-policy-final.log`: 169 passed, including exact oracle equality for large odd/even populations, modes, clipping tolerance, invalid values and skipped policy cases.
- `v18-final-tests.log`: 268 passed, 2 large-write tests deselected after an earlier stalled run.
- `v18-cache-final.log`: the complete restart suite subsequently passed all 52 tests, including both deferred writes, occupied-lock hits, cancellation and no extra disk access on memory hits.
- The first broad run was interrupted; the pre-final cache fast path also failed two background-yield tests. Restricting the bypass to occupied locks preserved the normal hot-memory path; final suites above are green. Do not count the interrupted run as passing.

## Measurements

`v18-policy-benchmark.log`: random numeric populations, identical outputs/diagnostics verified. At 238,142 rows, pure policy samples 211.8/277.0/210.3 ms; accelerated 1379.0/63.7/61.0 ms. At one million rows, pure 968.7/950.2/941.8 ms; accelerated 247.7/252.4/245.8 ms. Keep the slow first accelerated sample; these are component timings, not full search latency.

`chinese-focused-cc6201d3/report.json`: actual isolated 238k catalog, existing model/query caches, source service. Queries took 33.98/5.37/3.46s. The first vector phase took 22.30s; watchdog samples located it in `_scoped_scores`, without proving the underlying native/disk cause. This script had not set the BLAS/OpenMP limits used by the desktop. No vector algorithm was changed based solely on this sample.

`measure_chinese_focused.py` now defaults both thread limits to four before importing NumPy and records the effective settings. `chinese-focused-01da869b/report.json`: repeated-cache queries took 2.73/0.48/0.47s, retaining counts 431/2000/852 and the same first five names. The OS cache was not flushed, so the full timing difference cannot be attributed to thread settings or this patch. This is not cold-install, native IPC or UI paint acceptance.

## Release

Final location: `portable-candidates/search-cache-20260923-v18/SFX Desk Personal`. Both official launchers now use this directory. No app restart was performed. Production libraries, models and audio are not modified or rescanned.

- GPU worker build `v18-worker-build.log` completed successfully. Frontend/native executable is byte-identical to v17; no UI changes.
- `v18-package-parity.log`: 23 current-source modules verified, including runtime, pure policy, accelerated policy and service wiring.
- `progressive-package-qa-ed0dcdb7a8/report.json`: 10k synthetic rows exercise the large accelerated path; exact/progressive first-page parity, 9999 exact results, focused limit contract, normal EOF/exit 0. Focused random vectors legitimately produce no above-threshold results.
- `gpu-worker-qa-f6e6c7d1a4/report.json`: actual CUDA indexing, two valid files and one corrupt-file skip, semantic search, normal exit 0.
- `chinese-focused-fb5b2a7a/report.json`: fresh translation/verification primary caches and a new model path with installation seed; three queries 3.94/1.82/1.58s. OS cache not flushed. This is source-service measurement against final package models, not native UI/IPC timing.
- `chinese-focused-a4e99f6d/report.json`: repeated caches in a new process, 2.92/0.46/0.91s. Counts 431/2000/852 and first five names match the v17 real-query record; not a full original SoundSeeker parity claim.
- Manifest: `.cache/v18-release/manifest.json`, 380 files. Prior launchers backed up there. Data-location sidecar hash unchanged: `45FB350885E2D28C6053DD9B4219744238B12BA0607865055675D7EF78001520`.
- Desktop SHA256: `685435DE7CCA859890617E3ACA398869EF3E5B534108C3001A1BF41E6EB0FB80`.
- Worker SHA256: `1DDD43296630668512C192A82CBAC79660A78134E9634DABCD00D51F2D321135`.

First uncached search still incurs model startup and text inference; do not promise universal instant search or constant latency as libraries grow. The 34s diagnostic sample is retained above. Native UI and cold-OS performance need separate observation.

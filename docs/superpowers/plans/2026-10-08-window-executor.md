# Remaining scan inference overhead

Scope: preserve the deployed storage-aware resampling, model, precision, every audio window, metadata and UCS. Measure full isolated ingestion, not GPU-only timings. Never disturb an active formal scan.

- [x] Inspect remaining hot path and verify no formal scan is running.
- [x] Add a tested benchmark-only bounded executor-reuse experiment, preserving batch submission limits and joining/cancelling all work on every exit.
- [x] Complete 14 exact CUDA runs. Early comparisons had large environmental fluctuations and are not claimed as speed evidence. Final reverse ABBA: isolated 41.944/42.243 seconds, reuse 40.892/41.121 seconds (2.58% less total time). Dispatch time falls from about 5.9 seconds to 0.1-0.14 seconds, largely overlapping inference. Eight window workers were slower than sixteen. Every vector, metadata and UCS output matches exactly.
- [x] Test and implement an isolated scan-owned window pool, then reject and revert it after integrated performance acceptance failed. No production pool module, runtime factory change or audio-prefetch callback is retained.
- [x] Complete eight integrated CUDA comparisons, bringing the total to 22 runs. Final reverse ABBA: baseline mean 25.768 seconds versus integrated mean 27.140 seconds, 5.3% slower. Every vector, metadata and UCS output still matched exactly. Prototype dispatch savings did not translate into accepted full-ingestion speed.
- [x] Verify rollback: 284 scanner/benchmark regression tests pass in 53.43 seconds; updated benchmark-only tests pass again. Recursive bytecode comparison confirms runtime and audio_prefetch match the deployed resampling release semantically. Active formal package hash is unchanged; read-only counts retain 5 libraries, 259530 audio files and 387042 vector mappings.
- Canceled: building and deploying a slower candidate. Retain the already deployed storage-aware resampling release.

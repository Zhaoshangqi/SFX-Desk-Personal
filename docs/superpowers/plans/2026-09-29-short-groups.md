# Safe short-file grouping

Approved continuation of measured group4 experiment. Keep the deployed prefetch2 build unchanged until complete acceptance.

- [x] Regression-first bounded adapter implemented: <=4 consecutive short files, source signatures, per-file failures/fallback, fatal cancellation propagation and bounded stale-cache cleanup.
- [x] Scan-only CUDA integration; original classification/commit order and validation retained. CPU/interactive paths unchanged.
- [x] Real 48-file A/B passed (warm baseline 2.408 s vs 1.551/1.519 s), exact parity; mixed 10 good short/long files plus corrupt file passed. 124 final regressions passed.
- [x] Results recorded in docs/short-file-groups-2026-09-29.md. Source only; packaging and formal deployment explicitly deferred, current prefetch2 release untouched.

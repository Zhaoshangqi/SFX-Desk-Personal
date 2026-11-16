# Single-open bounded decode

- [x] Regression-first bounded decoder with one audio handle for header inspection and decode; six tests failed before implementation, targeted 43 tests passed. Preserve cancellation, limits, float32 samples and source signatures.
- [x] Compare legacy/single/single/legacy: 82.864/64.400/64.491/63.003 seconds. First legacy run has cold-cache discovery cost; warm comparison does not favor single-open. Exact parity passes. Candidate code and tests subsequently removed, not shipped as an unused flag.
- [x] Test eight-file bounded decode queue: four/eight/eight/four takes 65.226/66.239/67.092/63.095 seconds. No gain; revert queue limits and tests to prior four-file implementation.
- [x] Diagnose source read path: Z: is a network share. Read-only 1/4/4/1 full-byte passes take 62.416/56.595/58.978/56.220 seconds, 85.5-95.0 MiB/s. No decode/model/index work included, no cache flushing, sources unchanged.
- [x] Restored implementation regression: 166 passed in 31.43 seconds. Findings documented in docs/source-read-bottleneck-2026-09-30.md. Formal build, model, source audio and formal database remain unchanged. No new speedup claim for this turn.

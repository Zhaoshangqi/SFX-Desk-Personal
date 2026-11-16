# Bounded prefetch depth experiment

- [x] Verify fallback hypothesis: all 240 real files qualify for prefetch; no synchronous size/duration fallback.
- [x] Test bounded depth four, ordered results and shutdown (27 tests passed). Keep default depth two pending measurements.
- [x] Compare two/four/four/two full ingestion: 100.820/91.800/92.336/101.105 seconds; exact stored vectors/UCS/metadata and unchanged sources verified.
- [x] Enable depth four for parallel CUDA scans (existing actual provider, otherwise configured provider); 48 short files show no measured warm regression and exact parity. Expanded regression: 146 passed in 51.55 seconds. Documented source-only status; formal packaging/deployment deferred.

Scope: decode overlap only, no inference/model/window/precision/search changes. At most four queued jobs each subject to the existing 64 MiB decoded-input and 120-second limits. Additional current-file/model allocations are outside that queue budget; it is not a total-process RAM limit. No formal database or audio writes.

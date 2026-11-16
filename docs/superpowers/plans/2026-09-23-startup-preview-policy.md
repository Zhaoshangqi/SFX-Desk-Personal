# Earlier first-page display and exact-search overhead

Scope: preserve full vector scoring, score bits, result order, filtering and production data. No approximate retrieval, rescans or application restart.

1. Completed: reproduce first-page cache waiting for library listing with a failing UI test.
2. Completed: read the validated cache after workspace readiness independently of library listing; preserve request lifetime and search sequence guards.
3. Completed: remove redundant scalar type validation only at the internal numeric vector boundary; retain public validation, score range checks and exact threshold calculation. All 20 isolated full snapshots matched; average warmed backend improvement was modest (557.60 to 548.72 ms).
4. Completed: build and verify desktop/worker, then point both official launchers to v23. Preserve production data and running application state.

Acceptance distinguishes cached first-page display from complete startup readiness, and warmed backend timing from click-to-render timing. Cache miss must still use the existing full browse. Do not promise instant startup or constant latency as libraries grow.

# Exact response optimization

User approved continuing the proposed optimization order. This iteration implements the first backend slice, without changing ranking, models, running processes or production catalogs. Preview audition and event push remain explicitly deferred, not claimed complete.

1. Completed: profile the isolated 238k service. Repeated scope SQL and random-order identity searchsorted are concrete costs; cProfile timings are diagnostic, not latency benchmarks.
2. Completed: regression-first sorted identity lookups and a single-entry bounded scope-ID cache. Cache only catalog-backed filters, bind pinned trusted catalog revision and original file identity, never favorites/tags/playlists. Return independent mutable sets. Preserve exact snapshot bytes and cancellation.
3. Completed: targeted regression 103 passed; six paired service runs retain all exact oracle bytes. One run exposed long-tail waits in SQLite history commit/catalog open, rather than the optimized computation. Preserved that evidence; after fixture/build activity ended, baseline/current warm means were 868/602ms. First query did not improve; no all-waits-solved claim.
4. Completed: packaged accepted changes; frozen-source, GPU, history and progressive gates passed. Both launchers now target v15; v14 and launcher backups are retained. Native UI/Chinese cold-start measurements, audition and push remain outside this backend slice.

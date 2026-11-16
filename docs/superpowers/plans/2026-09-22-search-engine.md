# Search engine scalability implementation

Approved direction: user delegated technical decisions and asked to start. Existing exact results, library membership, user metadata and raw audio remain authoritative. No silent truncation, automatic production rebuild or unvalidated approximate default.

1. Completed: exclusive-stage backend timing, bounded diagnostics and cooperative vector cancellation; timing/vector regression suite passed.
2. Completed for offline tooling: bounded transactional compaction validated on the isolated real catalog, with database backup and old files retained. Automatic maintenance and a user-facing rollback workflow are deferred; production was not compacted.
3. Completed for cooperative scheduling: foreground search priority between scan files and model windows, with pause/cancel regression coverage. Scanning-active performance acceptance is deferred.
4. Completed implementation: compact revision-bound primary-selection cache for scopes larger than the per-file cache, retaining the shared memory cap. Real seven-query top-50/count/score parity passed; expanded regression verification is in step 8.
5. Deferred to next milestone: approximate candidate retrieval plus original-vector reranking, Windows-portability and recall gates. No approximate default is implemented.
6. Deferred with approximate retrieval: first-page candidate delivery, total semantics, stable paging and result-within-result/export contracts; retain exact mode.
7. Deferred: 1m/3m, cold/warm, scoped/whole-catalog and scanning-active end-to-end p50/p95 acceptance. The current 238k catalog trial is not this acceptance.
8. Completed for candidate delivery: 329 expanded regression tests passed; independent v7 GPU worker build and isolated CUDA/scan/UCS/search/corrupt-file smoke passed. Production activation and native UI acceptance are deferred pending a controlled switch; no automatic scan resume.

The implementation is staged: early exact-path optimizations may ship before approximate retrieval. The full capacity/latency objective is not complete until steps 4-6 pass; synthetic vector timings are not end-to-end acceptance.

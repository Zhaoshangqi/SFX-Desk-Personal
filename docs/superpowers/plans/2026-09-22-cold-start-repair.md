# Cold-start repair

1. Completed: normal close, SQLite backup and production compaction; 5,042 active generations reduced to 6, with old generations/files retained.
2. Completed implementation: bounded, revision-bound primary-selection and translation restart caches; primary restart/corruption tests passed, expanded service regression pending.
3. Completed implementation: text-index unchanged-file proof with full verification fallback, including WAL identity; initial text/translation regression suite passed.
4. Completed: expanded regression; production packaged process-cold trials with concurrent facets; same-runtime v7/v8 exact top-50 and count parity on three comparison queries. Uncached Chinese first query is explicitly slower and documented.
5. Completed: final warmup correction build and CUDA/corrupt-file smoke passed; explicit warmup/new-query acceptance recorded separately; v8 promoted through both launchers and started. Desktop/worker identity and ready event verified, 238,395 audio records and six active generations retained, jobs completed=4/paused=1. Native visual acceptance remains user feedback, not inferred from worker readiness.

No deletion of user search history, raw audio, old generations or existing jobs. Rollback uses the preserved package and pre-compaction database backup. First-time unseen Chinese translations can still require model inference; do not claim constant-time or million-scale completion.

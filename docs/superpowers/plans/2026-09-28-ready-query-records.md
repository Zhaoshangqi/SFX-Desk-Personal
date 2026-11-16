# First unseen query after readiness

Acceptance clarified by the user: measure from first Search click after the application is ready, targeting 300–400 ms; report startup separately. Preserve exact scores/results and full shutdown. Do not precompute test queries or suppress slow samples.

1. Completed: v28 real packaged ready-state benchmark identifies 516–1512 ms material-row reads even after warmup. Four unseen queries take 1.897–2.424 s versus 0.427–0.693 s repeats. Startup-to-ready is 6.675 s.
2. Completed: implemented an experimental compact material-row cache guarded by pinned catalog revision and database identity. Favorites remain live; misses and changes fall back to SQL. No production index edits or model changes.
3. Completed: 27 cache/service/warmup tests passed. Four fresh-process full-result hashes match. Cache retains 106,221,875 bytes for this catalog, but rebuilding increases preparation to 12.7–53.3 seconds and query totals remain 0.72–1.40 seconds. This tradeoff fails the release gate.
4. Completed: experiment is default-off under SFX_PREPARE_MATERIAL_RECORDS=1; no package or formal launcher changed. Stable 300–400 ms first unseen query remains unachieved. Persistent ingest-time list projection and independent translation/encoding optimization require subsequent work rather than presenting this experiment as a fix.

The cache contains list columns only, compressed per row, with a 256 MiB retained allocation budget and 500,000-row cap. It is an in-process optimization, not a resident background service. Oversized/untrusted catalogs use the existing SQL path. Its startup cost and memory must be reported alongside query latency. Persistent projections and model replacement are outside this experiment.

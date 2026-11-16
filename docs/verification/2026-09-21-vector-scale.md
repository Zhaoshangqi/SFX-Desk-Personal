# Full-catalog vector retrieval scale

## Read-only baseline

Production profile: 238395 available file IDs, 5042 active generations, 238142 ranked vectors. cProfile identified about 4.9 seconds spent in repeated np.isin membership construction and about 5.0 seconds in generation loading during a 10.95-second cold-cache search. The 256-generation cache cycled through thousands of fragments on every query.

## Change

- Sort allowed file IDs once; use searchsorted membership for each fragment instead of rebuilding a lookup across the entire catalog per fragment.
- Cache fragments up to 1 MiB as immutable arrays rather than thousands of individual file mappings. Larger files retain read-only memmaps.
- Default generation slots increase to 8192, with 256 MiB budget for small-matrix arrays and a separate 64 MiB mapping budget. These do not describe total process memory or resident pages of large memmaps.
- Cache byte accounting is incremental rather than summing every entry on each admission.
- Keep per-query file stat/identity and mapping revision checks; avoid redundant resolve calls. Do not change score arithmetic, result limits, ranking or database contents.

## Measurement boundary

`.cache/diagnostics/profile_vector_scale.py` opens the production SQLite database read-only, uses a synthetic unit query vector and returns all ranked results. Cache-cold is a new application cache, not an OS cache flush. Measurements include profiling overhead and exclude translation, model loading/text encoding, BM25, fusion, snapshots and UI rendering.

Before: cold 10.962 seconds, warm 11.212 seconds. After: cold 2.584 seconds, warm 1.019 seconds. All four full-result SHA256 values match: `724931217dd1cf16e1d3dc72a42641e2410ab330d674ae41d4ec7fbcbbf23dbf`.

Reports: `.cache/diagnostics/scale-before.json`, `.cache/diagnostics/scale-after.json`; associated cold/warm profile text files contain stage timings. Three new tests first failed, then passed after implementation. Additional cache-budget-zero and same-path file-change tests were added. Final test and packaged smoke results follow after completion.

Final regression: 86 passed in 42.68 seconds (`.cache/vector-scale-tests.log`). Packaged GPU smoke passed using actual CUDAExecutionProvider, two synthetic clips indexed, a corrupt clip skipped, semantic search succeeded and worker exited 0: `.cache/gpu-worker-qa-ea1daf50b8/report.json`. No production scan was started. User approved normal v5 close and v6 launch after validation; end-to-end hybrid UI timing still requires confirmation.

Deployment verified: desktop PID 26464, worker PID 107896, ready at 2026-09-21T06:46:12Z. Existing personal-data/default retained. v5 closed normally; no forced termination or automatic scan resume.

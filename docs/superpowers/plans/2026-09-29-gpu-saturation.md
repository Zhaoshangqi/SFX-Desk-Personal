# GPU throughput experiment

- [x] Inspect model: fixed [1, 480000]. GPU-only 33 real windows: four workers 0.492/0.497 s; sixteen 0.384/0.359 s, exact vectors. No active production scan.
- [x] Add red-first limit/group tests, allow bounded sixteen-window concurrency and matching short-file groups. Initial 24 tests pass; scan default not yet changed.
- [x] Validate full ingestion: long-file high concurrency and cross-file long grouping did not improve elapsed time, so long-file default remains four and long grouping was removed. Retain memory-aware short groups: 48 files warm 1.421 to 1.214-1.225 seconds, exact vectors.
- [x] Expanded regression: 166 passed in 50.28 seconds. Actual GPU mixed short/long/corrupt-file test completes both modes with 10 written and one local failure, exact parity. Formal deployment deferred; 100-to-20-second target not achieved.

User permits higher GPU utilization and memory consumption, not reduced analysis or modified audio. RTX 3060 has 12 GiB VRAM. Do not replace the original model or enable TF32/FP16. A fixed batch input is a real constraint, not permission to reshape the model blindly. Stop the experiment on resource exhaustion rather than retrying an unbounded queue.

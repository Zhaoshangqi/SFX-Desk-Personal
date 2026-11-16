# Scan locality experiment

- [x] Compare ID/path/path/ID on 240 real files: 101.766/98.573/102.857/103.544 seconds. Exact vectors and metadata match; source signatures unchanged.
- [x] Reject production ordering change: marginal and inconsistent benefit, filesystem caching confounds results.
- [x] Implement regression-first mono/stereo mixing fast path with exact float32 sample parity, including arbitrary float bits and read-only input.
- [x] Measure isolated mixing and full ingestion: retain the lower-CPU mixing path, but reject any claim of improved complete-ingestion throughput. Formal build remains unchanged; no deployment in this experiment.

Scope: processing order only. Avoid a second full-library sorted copy in production; use SQL ordering if adopted. Do not claim improvement from a first filesystem-cache pass alone.

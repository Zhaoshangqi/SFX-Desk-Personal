# Large-catalog search performance

- Completed: measured read-only real-catalog cold vector retrieval at 10.950 seconds, approximately five seconds each in per-fragment membership rebuilding and vector loading.
- Completed: reproduced three failing regression tests for repeated membership construction, small-file memmaps, and explicit matrix memory budget.
- Completed: one sorted allowed-ID lookup, bounded small-matrix RAM cache, constant-time cache accounting; preserve exact scoring and file identity validation.
- Completed: full-catalog vector profiling, 238142 results with identical SHA256 before/after; cold cache 10.962 to 2.584 seconds, warm cache 11.212 to 1.019 seconds. Not end-to-end hybrid latency.
- Completed: 86 regression tests and real CUDA packaged smoke test passed.
- Completed: user-approved normal v5 close and v6 launch; desktop PID 26464, worker PID 107896, ready at 2026-09-21T06:46:12Z. No auto-resumed scans. End-to-end hybrid UI acceptance remains for user confirmation.

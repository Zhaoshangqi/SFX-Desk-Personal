# Search latency follow-up

Continue the approved search main-path optimization without changing model, ranking formula, threshold, result cap or production data.

1. Completed: cached text request timed out behind held initialization lock. CPU thread experiment retained existing configuration. Pure versus accelerated policy baseline recorded, including a slow initial accelerated sample.
2. Completed: validated persistent hits can bypass an occupied inference lock; uncontended memory-cache path stays unchanged. Large numeric policy batches use NumPy summary statistics while preserving the pure policy decision path and fallback.
3. Completed: policy suite 169 passed; backend suite 268 passed with two long-write cases deferred to separate run; complete text restart suite then passed all 52, including the two cases and additional memory-hit/cancellation tests. Real-library repeated-cache run was 2.73s/0.48s/0.47s; the earlier 34s sample remains in the record. Benchmark thread settings now match the desktop's four-thread environment; different OS cache conditions prevent causal attribution of the whole timing change.
4. Completed: new GPU worker built; 23-module source parity, 10k-row packaged progressive/focused search, and actual GPU indexing/corrupt-file skip/search gates passed. New-location fresh-cache and repeated-cache source-service measurements recorded. Launchers now target v18 without restarting the user's app. Frontend/native binaries are byte-identical to v17 because those sources did not change. Native UI paint and genuinely cold-OS acceptance remain unverified.

CPU-only text inference experiment at 1/2/4/8 threads did not justify increasing the existing four-thread configuration. Keep it unchanged.

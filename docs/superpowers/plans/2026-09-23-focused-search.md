# Focused search main-path repair

Approved: default bounded relevant results, explicit full retrieval, independent startup preparation, Chinese cold-query acceptance. Preserve legacy policy/history and production state.

1. Completed: explicit focused policy (auto threshold plus top 2000 after personalization), fresh UI default and transparent limit diagnostics. Legacy all/auto/manual unchanged; browsing/keyword search not capped. Policy regression 142 passed; integration/warmup suite 207 passed.
2. Completed: independent translation startup lane, and cached translations read before the model initialization lock. Both bugs reproduced by failing tests; focused cache/warmup suite 10 passed. This does not remove model startup cost.
3. Completed: traced fresh verification to 31 seconds of translation setup. Added install-bound model verification seed generated only after real checksums pass; moved/modified files miss the cache and reverify. Seed regression 5 passed. Fresh translation/verification cache and new model-path experiment: first Chinese query 4.56 seconds; subsequent 1.92/1.73 seconds. OS cache not flushed; no instantaneous-start claim.
4. Completed: final worker/UI built and source parity (22 modules), focused/exact progressive protocol and actual GPU/corrupt-file gates passed. Official launchers now point to v17. No production restart or index modification. Native UI and broader cold/new-library p95 remain deferred acceptance, not claimed complete; no unconditional second-level guarantee.

Threshold remains our documented heuristic, not a reverse-engineered SoundSeeker formula. Full-vector scoring is still required; no constant-time claim. Snapshot result count is bounded before identity capture, not after page creation.

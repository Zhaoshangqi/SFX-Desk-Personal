# Exact search: avoid transient full-library objects

Continue the approved exact-search optimization scope. Do not change scoring, thresholds, stable ties, personalization, full candidate coverage, or production data. No ANN substitution.

Evidence: previous paired benchmark attributes about 182 ms to fusion/filtering. The code converts every fused numeric row to a Python tuple and then discards most of those tuples during focused retrieval. Startup preview still serializes workspace loading before native cache reading, although both can be read concurrently and compared before display. The current production startup cache was checked read-only and is valid.

1. Completed: add failing bitwise-parity tests for columnar fusion/filtering and concurrent startup reads.
2. Completed: keep fused scores as numeric arrays until the existing policy selects retained rows; preserve scalar/public fallback and early-return policy behavior.
3. Completed: start cache reading alongside workspace loading; keep scope, lifetime and search-sequence guards and no-cache fallback. Stop automatic ANN preparation for exact startup; explicitly requested legacy preview/fast queries start it lazily.
4. Completed: paired real-catalog tests including fresh query caches, build and isolated package gates passed; both official launchers target v24. Universal one-second cold startup/search remains unachieved, explicitly not claimed.

Acceptance: complete retained snapshot hashes must match. Report measured gains without claiming a universal one-second bound. Native launch/paint time remains distinct from backend timing. No commits or automatic application restart.

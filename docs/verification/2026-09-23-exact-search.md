# v20 complete-search performance follow-up

## Requirement

Preserve complete retrieval, scoring, thresholding and ranking. No approximate candidate restriction. New desktop searches no longer offer the approximate strategy. Old approximate snapshots remain labeled as such; their draft maps to complete focused search when running a new query. The legacy backend policy remains for compatibility, not as the new search default.

## Changes

- Complete FTS queries select the verified index row ID instead of loading the identical stored file-ID field. Original BM25 weights, expression, ORDER BY score and LIMIT remain unchanged. Tests include 4000 tied rows crossing the 2000-row cutoff.
- The internal catalog fusion path consumes SQLite int64 IDs and numeric vector-search output without repeating the generic scalar-type dispatch over every row. Finite-score validation, global maximum, full candidate scoring, duplicate handling and the float64 formula remain shared with the generic implementation. Arbitrary callers still use the generic validated entry point.
- For focused/auto/manual fusion, apply the unchanged threshold membership filter before stable score sorting. No candidates are excluded beyond the existing policy. Personalization and final result limits retain their order. Unfiltered search retains full numeric sorting.
- v19's lean result-row projection remains active in full search as well.

## Correctness and performance

Baseline: `.cache/exact-search-dc652abe/report.json`.
Intermediate sort/FTS-only experiment: `.cache/exact-search-745d0397/report.json`.
Final: `.cache/exact-search-63a2f7bc/report.json`.

All 20 Chinese queries have identical SHA256 fingerprints of the entire retained snapshot (IDs, ordering, fused, keyword and semantic score bits) between baseline and final. Fresh and repeated searches also match internally. This is full focused search over 222515 eligible vectors, not ANN. No threshold or result-count change is claimed as an optimization.

Final backend times: fresh per-run translation/embedding caches 564–1863 ms; repeated queries 414–527 ms (upper median 439 ms). Mean repeated-query fusion-stage time changed from 219.14 to 155.56 ms. Translation, encoding and cold initialization still matter. The initial sort-only experiment did not demonstrate stable end-to-end improvement and the baseline contains a 9.65-second outlier; that outlier is not attributed to the code edits.

These are isolated source-service measurements on an existing real-catalog copy, not desktop/UI/IPC timings. OS caches were not flushed; unit checks overlapped some measurements, so these are indicative timings rather than controlled universal latency guarantees. Production database, source audio and running app were not changed.

## Verification

- `.cache/v20-green.log`: 217 passed, 3 opt-in benchmark tests skipped. Includes generic and catalog fusion oracle parity, finite validation, deferred stable sorting, full-search service and FTS checks.
- `.cache/v20-ui-green.log`: 9 passed; full-search default, absent approximate option and legacy draft conversion.
- `.cache/v20-integration-retry.log`: 58 integration, focused-policy, accelerated-policy and service tests passed. Initial owned verification processes waited during concurrent package work and were stopped after recording their command-line identities; retry explicitly used four BLAS/OpenMP threads as the desktop does. This is not proof of the waiting processes' root cause.
- `.cache/v20-ui-build.log`: TypeScript/Vite passed.
- `.cache/v20-native-build.log`: release build passed; existing import-library linker message emitted as a warning.

Release promotion requires the separate package-source, progressive/full-search and GPU/bad-file gates. Build/test results are not native visual or audition acceptance.

The first progressive package gate failed its legacy approximate-result assertion (`.cache/progressive-package-qa-7d1a8391d0/report.json`); complete first-page parity passed in that run. The verifier now records the fast execution diagnostics before asserting, rather than losing them on failure. No production fallback logic was relaxed to pass the gate. Failed outputs are retained.

Model seeding was retried after the initial verification wait; the retry independently verified hashes then refused exclusive creation because the first seed had already appeared. The existing seed parses as version 1 with six entries and was not overwritten.

## Release evidence

- Package: `portable-candidates/exact-search-20260923-v20/SFX Desk Personal`.
- `.cache/v20-package-parity.log`: 24 packaged backend modules match current source.
- `.cache/progressive-package-qa-975f2ab839/report.json`: passed full/progressive parity, focused policy and legacy fast compatibility, clean exit. Earlier failed attempt retained as noted above.
- `.cache/gpu-worker-qa-71714785ae/report.json`: passed actual CUDA audio inference, valid-file indexing and corrupt-file skip, clean exit.
- `.cache/v20-release/manifest.json`: hashes of 380 files; previous launchers backed up alongside it.
- Desktop SHA256 `03825E21828EC4C21E7B609D9C3EA11A62CAC14593B5CBC0771CD0490FEE66FB`.
- Worker SHA256 `C729F3A8E4B456E0205067C8BE64EEED23CA2B8A413E38F20C8E2A992E90CFFE`.
- Both project launchers now target v20. Data-location sidecar unchanged; no user process restarted. Normal restart through the project launcher is required.

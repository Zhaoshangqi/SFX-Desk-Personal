# v22 vector-scope reuse

## Change and correctness

Complete search previously repeated mapping membership lookups in generation selection and then again before scoring. Selected row positions are now reused when the exact sorted allowed-ID bytes, generation ID and full mapping identity match. Position arrays are read-only, with a 16 MiB accounted-payload limit and at most 32 entries. Matrix stat/compatibility checks and query-specific full scoring are unchanged. Retired or reloaded generations evict their selections; changing a filter, mapping revision or generation cannot reuse another selection.

This is a mapping cache, not approximate candidates or cached scores. No vector arithmetic, threshold, ranking formula or result limit changed. A cache miss computes the original membership expression.

`.cache/v22-vector-tests.log`: 101 passed. `.cache/v22-integration.log`: 25 passed including expanded cache tests, changing queries/scopes versus disabled cache, cancellation, eviction, revision and generation identity. Existing vector tests cover mapping edits, file changes, invalid matrices, retirement and complete ranking behavior.

## Measurements and limitations

Independent before/after reports: `.cache/exact-search-d386e676/report.json` and `.cache/exact-search-1898c242/report.json`. All 20 entire retained snapshot hashes match. Average repeated-search vector stage decreased from 142.88 to 105.64 ms, but total repeat median increased from 521.97 to 546.91 ms. Therefore those runs do not demonstrate an overall speedup; machine-load variation must not be counted as improvement.

Controlled order comparison: `.cache/vector-scope-pairs-00a20db4/report.json`, same warmed service, twenty queries, enabled/disabled order alternated, each state warmed before measurement. Every enabled/disabled full-snapshot hash matches.

- Vector stage average: disabled 140.50 ms, enabled 100.99 ms (about 28% less).
- Total backend average: disabled 540.80 ms, enabled 530.80 ms (about 2% less).
- Total upper median: disabled 556.53 ms, enabled 509.84 ms; 14/20 enabled samples faster.
- Enabled total range: 314–796 ms. Do not present this as a guaranteed latency bound or claim that total search is 28% faster.
- Six selection entries used 12460352 accounted bytes, below the 16 MiB limit.

All measurements use an isolated existing real-catalog copy with complete focused search, not native UI/IPC timing. The paired run uses warmed translations/embeddings, so it is not a first-query comparison. Source audio, production database and running user app remain unchanged. UI, encoding and startup remain separate opportunities, not completed optimizations in this release.

## Packaged verification and promotion

- Package: `portable-candidates/vector-scope-20260923-v22/SFX Desk Personal`; unchanged v21 desktop frontend, updated worker.
- `.cache/v22-worker-build.log`: successful worker/native-math build.
- `.cache/v22-package-parity.log`: 27 packaged modules match source.
- Initial progressive gate `.cache/progressive-package-qa-3531cd06d8/report.json` failed an overly strict legacy-fast assertion after receiving an explicitly labeled complete fallback (`index_unavailable`); complete-search parity passed. The verifier now records up to five attempts, accepts only this documented transient reason for retry, verifies each fallback against complete focused results, and still requires the approximate branch to succeed. No production behavior changed for this test.
- `.cache/progressive-package-qa-d72e4910df/report.json`: passed, clean exit; full/progressive parity and legacy policy compatibility verified.
- `.cache/gpu-worker-qa-733eae4ace/report.json`: passed actual CUDA audio inference, bad-file skip, native exact translation activation and Chinese query, clean exit.
- `.cache/v22-release/manifest.json`: 381 file hashes. Previous launchers backed up alongside it; both project launchers now target v22.
- Data-location sidecar remains unchanged. No user process restarted, no production rescan. Normal restart through the project launcher is required. Package gates do not prove native UI latency or audition quality.

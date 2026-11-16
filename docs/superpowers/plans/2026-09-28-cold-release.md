# Cold search release

1. Completed: harden native-session opt-out and fallback. Regression: 74 passed plus one timing-sensitive warmup failure; isolated fallback/warmup recheck: 14 passed. No timing threshold was weakened.
2. Completed: four fresh-process source pairs established 20–39% improvement and exact snapshot parity (`cold-prepared-03b5b3d2`). Final fallback/default changes will be measured in the actual package rather than repeating source-only acceptance.
3. Completed: validated external-archive candidate, exact result parity, GPU/corrupt-input handling and clean worker exit. Added and tested focused identity-cache restoration. Retain failed/transient and slow samples in the release report.
4. Completed: both formal launchers select v26; v25 and launcher backups remain intact. Candidate inventory contains 388 files, data-location sidecar unchanged. Report startup, first-query and repeat timings separately; universal one-second behavior is not achieved.

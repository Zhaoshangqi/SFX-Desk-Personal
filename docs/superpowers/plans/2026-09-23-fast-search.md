# Fast search implementation plan

Approved by user: approximate fast search with complete search retained for comparison. No guarantee of universal sub-second cold search. Preserve running app and production data.

1. Complete: implement explicit `fast` policy and bounded ANN candidate path, with regression tests proving no full semantic scan on ready-index success.
2. Complete: expose fast/complete controls and persistent approximation/fallback labels; preserve old histories, pagination, filtered scopes, and parent approximation provenance.
3. Complete: test ready, unavailable, stale, empty, cancellation and candidate validity. Benchmark uncached queries on isolated real data and compare fast versus full top results without claiming automatic quality certification.
4. Complete: build and verify separate release; switch launchers only after package gates, without restarting user app.

Design: fast requests use up to 4096 ANN candidates plus at most 2000 keyword candidates rescored using original CLAP vectors. Exact within-candidate fusion and personalization preserve current formulas; recall remains approximate. Fast mode uses an explicit absolute 0.20 semantic floor, not a falsely global MAD estimated from ANN-selected rows, then keeps at most 2000 results. Complete focused mode retains the original full-distribution threshold. No global full count is claimed for fast results.

Unavailable/stale/busy/empty ANN falls back visibly to complete focused search. Small scopes of <=4096 eligible files use exact focused search directly. New generations continue to invalidate/rebuild the existing sealed background index; no stale view is served. Old histories retain their strategy. Index preparation latency is separate from ready-state query timing. Existing model warmup and asynchronous history/facets remain in place.

Files: retrieval_policy.py, fast_retrieval.py, desktop_service.py, contracts/search-model/controls/status/result header; backend and UI regression tests; isolated benchmark and package verification scripts. No source SoundSeeker, license, audio or production index changes.

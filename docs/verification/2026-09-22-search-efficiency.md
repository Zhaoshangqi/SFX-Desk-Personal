# Search efficiency iteration — v11

## Implemented production changes

- Pages retrieve metadata in batches of at most 500 IDs, rather than one query per visible row. Snapshot order, missing-row errors and member identity validation remain intact.
- Sparse scopes read and score only selected rows when a generation has at least 4096 rows and less than one quarter is selected. Temporary gather buffers are bounded to 2048 rows. Zero-limit warmup loads mappings without scoring the whole matrix. Stable partial top-k avoids sorting discarded candidates and retains boundary tie order.
- Foreground search pauses the frontend thumbnail queue, requests cancellation of owned in-flight thumbnail work, and rejects stale replies. Facets and history were already asynchronous relative to displaying rows; this iteration does not pretend to introduce a new provisional-result protocol.
- Warmup waits between stages and catalog batches/components while foreground search is active. Scanning adds cooperative checkpoints. Native inference already running is not forcibly interrupted.
- New scan batches periodically merge small index generations through bounded tiers. Unchanged files continue using existing incremental reuse. One maintenance step processes at most 65,536 rows and retains old published generation files for existing readers. Expected maintenance errors are surfaced in progress and backed off without failing a successful scan.
- Review fixes bound publication validation to selected generations, remove only verified-unpublished candidate output on cancellation, and check cancellation without acquiring another database lock inside the publication transaction. Late cancellation cannot be lost if the worker has just finalized a pause.

## Source verification

Executed suites (overlap exists; do not sum these as unique tests):

- Vector cache, contract, score and bounded-work suites: 97 passed.
- Page batching, search performance, sessions and history backend: 62 passed.
- Candidate module with actual optional backend plus vector bounded/contract/score suites: 116 passed.
- Service warmup priority, warmup helper, priority and compaction suites: 54 passed.
- Compaction independent-review, maintenance, compaction and indexer suites: 35 passed, followed by focused checks after final race fixes.
- Foreground thumbnail/UI tests: 22 passed; frontend typecheck and production build passed.
- Cancellation-signal tests after final late-cancel fix: 4 passed.

Four existing `test_search_startup.py` tests fail: three old translator doubles do not accept `verification_cache`, and one expects external-reference verification before filter preparation. All four were reproduced using the DesktopService code extracted from the unchanged v10 executable, with current supporting modules, in isolated fixtures (`.cache/v10-startup-baseline.log`). They were not hidden or claimed passing and were not repaired as unrelated work.

## Component measurements

`scripts/benchmark_scoped_vectors.py`, `.cache/scoped-vectors-scale-20260922/report.json`: 2000 selected rows from synthetic normalized 512-dimensional vectors, three warm samples after a primer.

| Corpus rows | Whole-generation scoring median | Scoped scoring median |
| ---: | ---: | ---: |
| 238,395 | 9.42 ms | 1.90 ms |
| 500,000 | 18.39 ms | 1.61 ms |
| 1,000,000 | 37.11 ms | 1.76 ms |

Score agreement tolerance: 1e-6. These are vector-only measurements, not full filtered-query latency; scope extraction, translation, SQL, ranking and UI are excluded. They do not establish million-item end-to-end latency.

## Candidate-index experiment — not production enabled

Optional USearch 2.26.2 is installed only in `.cache/candidate-runtime`. The new standalone `candidate_index.py` supports immutable generation/model bindings, artifact checksums, cancellation between batches, bounded pending/delta rows, original-float32 reranking, and explicit unavailable fallback. It is not connected to the formal search path, and the packaged runtime does not require this optional dependency.

Actual backend documentation: https://github.com/unum-cloud/USearch/blob/main/python/README.md

An isolated copy of 238,142 real catalog vectors was evaluated on 20 selected English descriptions, using 2000 candidates and exact top-100 comparison:

- Mean Recall@100: 99.95%.
- Candidate retrieval plus original-vector top-100 rerank: median 6.72 ms, p95 9.61 ms.
- Build: 61.78 seconds; verified reopen: 2.40 seconds.
- Evidence: `.cache/scalable-candidate-real-20260922-report.json`.

The report deliberately retains `representative=false`, `production_proven=false`, `usable=false`: this selected query set is not comprehensive user-quality acceptance. The script's exact baseline is its chunked validation implementation, not the shipped search engine, so its 173 ms baseline must not be advertised as a measured v10-to-v11 speedup. Translation, mixed ranking, personalization, scope filtering, full counts, updates and native UI are outside this ANN measurement.

## Remaining acceptance

The formal path still returns complete exact results. Default top-2000 versus complete-result behavior was presented as an optional user choice; no silent truncation was introduced. Bounded candidates need full service/UI integration and representative mixed-search recall validation before default activation. The complete first-page asynchronous protocol and million-item end-to-end acceptance are not complete and must not be described as delivered by this release.

## Packaged verification and promotion

Package: `portable-candidates/search-efficiency-20260922-v11/SFX Desk Personal`.

- Native desktop frontend/Rust release build succeeded; GPU worker final build succeeded (`.cache/scalable-v11-build-release.log`).
- Packaged history persistence, paging, refinement and three-worker restart checks passed: `.cache/search-tree-verifier-bbb85293-7922-461a-9b1d-5b854a147dc0/report.json`.
- Packaged actual CUDA, two synthetic successful vector/UCS writes, one corrupt-file skip and semantic search passed: `.cache/gpu-worker-qa-6693d3e300/report.json`.
- Additional final publication/cancellation focused checks: 6 passed; broader indexer/progress run: 31 passed. No aggregate unique-test count is implied.
- Extracted packaged code signatures were compared against current source for all seven affected backend modules; all matched (`.cache/verify_v11_revision.py`).
- Both official launchers now target v11; v10 launcher backups and package hashes are in `.cache/search-efficiency-v11-release`. Old v10 package retained.

Existing production data and processes were not changed or restarted; no production scan was resumed. The existing data-location configuration is retained. Normal close/reopen is needed to use v11. These are automated source/packaged-worker checks, not native UX or audition acceptance. No ANN/provisional-result integration or million-item end-to-end guarantee is claimed.

# Exact search hot-path iteration

## Changes

- `primary_eligibility_cache.py`: check the revision-bound, exact-scope RAM selection before opening the restart cache. Promote a verified restart selection into the same bounded RAM cache. Zero-byte budgets, catalog edits and scope changes retain their old correctness behavior.
- `semantic_text_index.py`: do not publish an identical file/catalog verification proof on every search. A valid proof read after restart also seeds this publication marker. Catalog or index changes still run validation/synchronization and publish a new proof. This is an optimization of disposable cache writes, not a new trust boundary.
- `vector_search.py`: reuse cached generation mappings for scope membership instead of repeated SQL probes over every allowed ID. New/revised mappings use the SQL fallback. Tiny scopes (up to 800 IDs with more than 4096 cached rows) retain the SQL lookup to avoid walking the whole catalog. Relevant matrices are still validated on every use.

The desktop already displays the result response without waiting for history-tree saving. This iteration reduces prerequisites of that response. It does not add an asynchronous first-page protocol, truncate full results or implement approximate nearest-neighbor retrieval.

## Rejected experiment

SQLite documents weighted FTS5 rank ordering as a possible improvement: https://www.sqlite.org/fts5.html#sorting_by_auxiliary_function_results . Tested against the actual lexical index, the alternative preserved results but was slower on five of six sample queries. It was reverted. The benchmark retains both SQL forms for reproducibility; production retains its original weighted BM25 SQL.

## Evidence

- Failing tests were observed before implementing redundant-write elimination, RAM promotion, warm SQL-probe elimination, tiny-scope dispatch and restart proof reuse.
- Expanded regression: 247 passed (vector contracts/scores, lexical index, primary eligibility, paging/snapshots and timing).
- Final lexical/restart regression after the last proof-reuse change: 15 passed.
- Separate mutation and zero-RAM-budget checks: 2 passed. These runs overlap; do not add them as unique test counts.
- Read-only component benchmark: `.cache/exact-hotpath-20260922/components-final.json`. Five alternating measured rounds after warmup, full vector ID/order/score comparison. All-library vector step median 428.106 -> 276.563 ms; Boom One 124.642 -> 68.845 ms; SoundMorph 50.885 -> 34.653 ms. Tiny libraries stayed approximately 3 ms rather than regressing to 9 ms. Query vector is deterministic synthetic input: these timings are not a model-accuracy or full-app benchmark.
- Isolated catalog/model-runtime comparison: `.cache/exact-hotpath-20260922/service-trial2/report.json`. SQLite online backups and copies of six active matrices; no service was constructed against live production data. Four English queries, three measured alternating rounds per variant after warmup. Full snapshots, including every ID and score, match byte-for-byte.

| Query | Baseline median ms | Optimized median ms |
|---|---:|---:|
| armor | 1219.577 | 926.639 |
| sword | 1178.412 | 934.321 |
| heavy wooden door | 2002.410 | 933.840 |
| spider web shooting | 1183.713 | 995.427 |

Baseline re-enables the three former hot-path behaviors using benchmark-only subclasses in the same runtime. It is not a separate v8 binary comparison. Regression tests were running during this trial, so these are comparative samples, not quiet-machine p95 or cold-start guarantees. English queries and cached text embeddings exclude uncached Chinese translation and first model load. UI/IPC latency is not measured.

## Review and delivery

Self-review focused on scope exclusion, mapping revisions, matrix file validation, cache byte budgets, mutation invalidation, unchanged full-result contracts and cancellation checkpoints. No reviewer subagent was available; no independent review is claimed.

Source and worker build are prepared for a separate v9 candidate. Production launchers still target v8; no running application has been replaced and no production scan has been started or resumed. Packaged smoke results are appended after completion.

Packaged acceptance completed: `portable-candidates/exact-search-20260922-v9/SFX Desk Personal`. Worker executable hash matches the build output. `scripts/verify_gpu_worker.py --corrupt-audio` passed with exit code 0; report `.cache/gpu-worker-qa-710d30b8cb/report.json`. Two synthetic files generated vectors and UCS, the corrupt file was skipped, semantic search returned two results, and actual CUDA execution was confirmed in the worker log. This is packaged integration evidence, not native UI or real-catalog packaged latency acceptance. Both production launchers were re-read and still select v8.

## Remaining work

- Candidate acceptance and approved production switch; native UI timing and interaction checks remain separate.
- Two-stage candidate retrieval plus original-vector reranking, bounded incremental index, exact fallback and recall/quality gates.
- Stable paging, accurate count labeling, within-results and export contracts for a future provisional first-page path.
- Million-scale, new-library indexing-active, cold/warm and uncached-Chinese p50/p95 benchmarks. This iteration still has linear full-catalog work and does not guarantee constant time as libraries grow.

## Approved production activation

After the user confirmed the switch, v8 desktop 90408 and worker 31348 exited normally. Both launchers now select the v9 candidate directory as the active release. Prior launchers and diagnostic snapshots are retained in `.cache/exact-hotpath-20260922/activation`.

V9 desktop 104884 and worker 88488 were verified at the expected executable paths; worker ready at `2026-09-22T04:21:31.604137+00:00`, session `b4de6e0f-feda-47f1-878d-e105f0a59799`. The desktop window reports responding. Before/after read-only catalog snapshots match: 238395 audio rows, six active generations containing 238142 vector rows, jobs completed=4/paused=1. No scan resumed. This confirms controlled activation and catalog preservation, not native UI search-latency acceptance.

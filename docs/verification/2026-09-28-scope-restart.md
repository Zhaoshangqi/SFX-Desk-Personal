# Exact scope restart cache

## Implementation and release boundary

Source now persists the selected asset-ID scope, not query answers. The cache binds the database path and file identity, trusted catalog revision and schema, SQL scope and parameters. It validates digest, payload shape, positive sorted unique IDs and row limits. Untrusted, changed or invalid data falls back to the original SQL. User-state scopes marked uncacheable bypass persistence. Clearing during restore prevents publication.

The service uses a 4 MiB, two-entry cache with its existing deferred writer; shutdown drains that writer and no resident service is added. Search scoring, models and BM25 ordering are unchanged. Formal launchers still select v26; these source changes have not been packaged or measured in the native window.

## Tests

- `.cache/scope-restart-red.log`: initial six failures before constructor support.
- `.cache/scope-restart-green.log`: initial 17 passing scope cases.
- `.cache/scope-restart-regression.log`: 41 passed, covering scope, service, cancellation and restart-cache behavior, including invalid IDs and clearing during load.

## Measurement boundary

Each sample starts a fresh Python process, disables model warmup and uses empty translation/text-query caches. Existing catalog, vectors and OS file caches remain. Times start inside the child script and end at the backend response: they exclude parent process creation and native UI rendering. Modes alternate order. Baseline disables scope persistence; both use the same native prepared-model path.

All four full retained-result snapshot hashes matched in each of two runs, eight comparisons total. This is stronger than comparing only visible rows, but is not proof for every possible query.

| Query | First run baseline / cache (ms) | Repeat baseline / cache (ms) |
| --- | --- | --- |
| 枪械 | 2807 / 3876 | 2993 / 2666 |
| 森林里的鸟叫 | 2960 / 3132 | 3195 / 3136 |
| 金属碰撞 | 3180 / 2747 | 3438 / 2997 |
| 雨滴打在金属屋顶上 | 3178 / 2899 | 3317 / 3105 |

Reports: `.cache/cold-prepared-3a8158ad/report.json` and `.cache/cold-prepared-4cc049f1/report.json`. The initial run includes first cache creation. Its scope stage was 217–230 ms without persistence, 226 ms on first creation, then 67–79 ms on hits. The repeat improved total time in all four pairs by 59–441 ms; the initial run did not. Model/translation and disk variance still dominate the remaining seconds. Do not describe this as universally subsecond or a uniform end-to-end gain.

## Rejected experiment

`scripts/probe_exact_fts_rank.py` compared native FTS rank ordering with existing BM25 SQL on eight expressions, retaining a cutoff-tie fallback. Results matched but timings varied widely in both directions, so production ranking SQL was not changed. Evidence: `.cache/exact-fts-rank-6050ea44.json`.

## Next release gate

Build a separate candidate, verify archive/source parity and shutdown, then compare packaged fresh-process searches in both orders, including first cache creation. Do not replace v26 solely on these source timings. No running app, production index or source audio was changed by the benchmark.

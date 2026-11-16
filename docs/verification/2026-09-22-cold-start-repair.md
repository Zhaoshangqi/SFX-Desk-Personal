# Cold-start production repair

## Evidence and scope

The v7 live request took 112.891 seconds: scope 46.389, vectors 37.806, translation 15.781, keyword 11.217. Two earlier requests were cancelled after 26.376 and 20.139 seconds. Live stacks moved from text-index validation to vector loading; there was progress, not proof of deadlock. The earlier warm-cache acceptance did not cover this production start condition.

After user approval, the v7 desktop and worker closed normally. Offline compaction acquired ownership leases and created `personal-data/default/backups/before-compaction-612288cf752145ca87ae77f400e4fa6b.sqlite3`. Active generations changed from 5,042 to 6; the source audio and old generations remain. No scan was resumed and no embeddings were regenerated.

## Implemented changes

- Primary selections persist as compact ID arrays keyed by catalog identity/schema/revision and exact requested ID-set hash. The caller still pins a catalog transaction. Payload checksums and membership checks reject corrupt selections; catalog mutations invalidate the key. The existing per-file revision cache remains the fallback. Sidecar payload budget is 64 MiB/eight entries, separate from the existing RAM limit.
- Translation results persist for exact prepared text, translation policy and model manifest/file identities; changed models invalidate results. Up to 512 entries/2 MiB are retained. New descriptions still require real inference.
- Text-index restart proofs bind file identity, size, modification/creation times and nonempty WAL identity. They are published only after successful, unchanged verification transactions. Missing/changed proofs force normal full verification; catalog changes still synchronize revisions. No full-verification bypass is claimed for changed or externally repaired indexes. Proofs use filesystem change detection, not protection against adversarial timestamp-preserving edits.
- Successfully verified model hashes persist with manifest content and file identity/time/size proofs. First use and changed files still undergo checksum verification; translation model checks retain expected-hash comparisons. The proof avoids repeatedly reading unchanged large model files on every process start, but is not a security boundary against malicious local cache modification.
- All caches are disposable SQLite sidecars; failures fall back to normal validation rather than substitute search results. They are bounded by payload size/entry count, not an exact SQLite on-disk file-size cap.

## Tests completed

- Restart cache and primary persistence: 81 passed.
- Text-index and translation initial suite: 16 passed; explicit changed-index rebuild and translation invalidation: 2 passed.
- Expanded service/primary/search guard regression: 99 passed.
- Final model-digest/translation/restart-cache regressions: 43 passed.
- Three known queries match the original baseline's exact top-50 IDs/scores and full counts after production compaction. This is a query sample, not an exhaustive accuracy claim.

## Acceptance boundaries

`scripts/accept_cold_search.py` starts a separate worker per query, disables background warmup, and issues facets concurrently with search. It records startup time separately from search RPC time and backend phases. It never starts a scan. Optional `--prime` performs explicitly measured one-time preparation before normal use.

Initial source-process trials reduced repeated metadata/fragment work, but revealed full model checksum reads could still take tens of seconds. The final model-proof change addresses that additional cause. Production package acceptance is recorded below when complete. OS filesystem cache is not forcibly evicted: these are process-cold tests, not a power-cycle or storage-cold guarantee. First-time library indexing, genuinely changed models and uncached translations still have preparation costs. Million-scale ANN and frontend progress-stage UI remain separate work.

## Packaged production-data acceptance

After explicit one-time cache preparation, five independent v8 workers ran with warmup disabled and concurrent facets. Search RPC seconds: armor 8.008; spider query 5.561; FPS armor sentence 7.511; sword query 6.073; previously uncached handcart sentence 11.790 (translation 6.210). Worker startup was separately 3.147-3.364 seconds. The first four reused durable translations where applicable; the fifth did not. This is not instant search and is not p95 acceptance. Report: `.cache/cold-start-repair-20260922/package-first-process.json`.

Comparing a development-runtime baseline directly to the GPU package revealed numerical/ranking differences, so that comparison was not promoted as package parity. A separate retained-v7 packaged worker was run against the same compacted catalog: all three overlapping query top-50 IDs, scores and full counts matched v8 exactly. Reports: `v7-package-baseline.json` and `package-first-process.json`. Source-only parity evidence above is scoped to the development runtime.

The translation warmup stage now explicitly creates the translator even if the warmup phrase already has a durable cached result. This prevents the result cache from accidentally skipping model preload for subsequent new descriptions. The final warmup regression suite passed 35 tests. The five warmup-disabled query measurements are unaffected by this warmup-only correction; the final rebuilt binary is separately smoke-tested and tested with warmup enabled.

Final rebuilt-worker CUDA/valid-and-corrupt-file scan smoke passed: `.cache/gpu-worker-qa-3154651e40/report.json`. A new Chinese door sentence, not previously cached, took 3.112 seconds after background warmup; startup was 4.178 seconds and preparation separately 13.678 seconds. That preparation is not included in the search duration and must not be presented as a 3-second cold launch. Report: `release-ready.json`.

## Production activation

Both launchers now target `portable-candidates/cold-search-20260922-v8/SFX Desk Personal`; prior launchers are retained under `.cache/cold-start-repair-20260922/launchers-v7`. New desktop PID 90408 and worker PID 31348 reached ready at `2026-09-22T03:49:09Z`, session `97b91a5d-d01a-4cb9-9653-1841767ba569`. Read-only post-start checks confirm 238,395 audio records, six active vector generations and jobs completed=4/paused=1. No scans resumed. Worker process readiness is not a claim of native UI visual or audition acceptance.

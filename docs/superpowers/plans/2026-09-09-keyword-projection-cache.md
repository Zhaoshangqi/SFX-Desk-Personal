# Keyword Projection Cache Implementation Plan

> **For agentic workers:** Use subagent-driven-development with the disjoint ownership below. No Git operations, desktop control or original-index writes. Keep all57/full R2-R9 gates open.

**Goal:** Remove repeated full-parent metadata reads/JSON projection while preserving exact keyword membership, current pinned metadata, parent scores and cancellation.

**Architecture:** Schema7 gives each joined file/details projection an independent random16-byte revision. A bounded service-owned cache retains exact projected strings, never raw JSON, audio, eligibility or query results. Each request reads current eligible IDs/tokens in its existing pinned transaction and fetches heavy metadata only for misses. No long-lived SQLite reader or global invalidate-everything token.

**Tech Stack:** Existing Python/SQLite/NumPy service and Rust shared-schema startup; no dependency installation.

## Evidence and scope

Parent: `2026-09-09-keyword-refinement.md`; design audit: `../../verification/2026-09-09-keyword-cache-design-audit.md`. The full157518-vector parent and all child bytes remain exact in the recorded baseline/short-circuit/covering-index runs. Text refinement is still approximately7-8s in one-sample diagnostics; blank approximately464ms and no-positive approximately341ms. No p95 acceptance or new package exists. The old0445 preview remains untouched.

The cache is an optimization of the approved projection only. Keep the exact imported/native field policy and existing matcher, including case-sensitive camel splitting, raw substring checks, phrases and prefixes. Precomputed tokens/lowercase copies, global fast paths, cached eligibility and model inference are outside the first implementation. If residual matching/read cost is still excessive, measure and plan a separate policy-tested optimization rather than claiming the cache met the final target.

Membership/filter SQL and text/token reads use one pinned catalog transaction. Preserve the existing separate pre-pin path-root resolution and later live page-hydration boundaries explicitly; this increment does not promise a single historical snapshot for every displayed field. Do not broaden this into a backup/hot-replacement feature.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Freeze cache and migration contract | completed | Read-only design audit plus full-scale source/profile/covering-index evidence and explicit contract below |
| Implement schema and bounded cache | completed | Shared v7 block implemented; cache18 first-pass tests plus32 expanded cache tests pass; migration worker finishing native/startup verification |
| Integrate scoped service and identity | completed | Integration92 passed29.31s; full parent bytes, light SQL, v6/v7 identity reuse, live favorites, changed metadata and close verified |
| Verify mutation, fallback and performance | in_progress | Synthetic100-path scan/16-record classifier, same-ID reimport and personal-restore tests pass; additional fallback/snapshot tests, independent review and20+ full-scale measurements underway |
| Package and preserve rollback gates | pending | Side-by-side App+Worker only after checks; untouched old package and owned pre-upgrade snapshot; no GUI/DAW claim |

## Task 1: Atomic shared schema7

Worker write scope: `src/sfx_model_kit/desktop_schema.sql`, `src/sfx_model_kit/desktop_store.py` initialization only, `desktop/src-tauri/src/db/mod.rs`, new `tests/test_keyword_projection_schema.py`, new `desktop/src-tauri/tests/database_keyword_projection.rs`, and directly affected existing migration tests if needed (list every change). Do not edit cache/service/identity/benchmark code.

- [ ] Write/run red schema tests before implementation: populated v6 upgrade, fresh schema, same-ID filename/details updates, no-op/unrelated updates, missing-details transitions, rowid aliases/reassignment/REPLACE, rollback, foreign-key cascades and invalid/future history rejection.
- [ ] Append only a new v7 block. `catalog_keyword_revisions(file_id INTEGER PRIMARY KEY REFERENCES audio_files(id) ON DELETE CASCADE ON UPDATE CASCADE, revision BLOB NOT NULL DEFAULT(randomblob(16)) CHECK(typeof(revision)='blob' AND length(revision)=16))`.
- [ ] Add six named AFTER triggers: `catalog_keyword_file_insert`, `catalog_keyword_file_delete`, `catalog_keyword_file_update`, `catalog_keyword_details_insert`, `catalog_keyword_details_delete`, `catalog_keyword_details_update`.
- [ ] File INSERT always upserts a fresh random token; DELETE removes its token. Broad UPDATE rotates on id/file_name changes and retires the prior ID as necessary. Do not use UPDATE OF, because rowid aliases must work.
- [ ] Details INSERT/DELETE rotate the associated existing file token. Broad UPDATE rotates both existing old/new IDs when file_id, metadata_json, description, keywords, ucs_category or ucs_subcategory changes. Null-safe IS NOT predicates avoid unrelated/no-op invalidation. No JSON parsing in triggers.
- [ ] Backfill all existing audio_files IDs once in the same transaction as migration7. Preserve v5/v6 definitions/tokens. Head7 startup must not run a whole-catalog backfill or repair missing revisions silently; query fallback handles missing rows. Both Python/native upgrade paths must be atomic and reject malformed/future startup histories without partial writes/checkpoints.
- [ ] Verify Python/native canonical schema parity, head7 idempotence, rollback at backfill/version-record failure, supported old upgrades and rejected future8. Only use fresh owned scratch DBs for execution.

## Task 2: Bounded exact-text cache

Parent files: new `src/sfx_model_kit/keyword_projection_cache.py`, new `tests/test_keyword_projection_cache.py`. Keep `keyword_refinement.py` pure and unchanged initially.

- [ ] TDD strict same-connection schema7 trust: exact canonical table/six-trigger definitions, valid migration sequence, schema cookie and shadow-table rejection. Isolate the v7 canonical probe; no execution of future blocks. Missing/malformed/old schema disables caching without writing or dropping eligible IDs.
- [ ] Cache identity is service/catalog incarnation, trust/schema epoch, PROJECTION_POLICY, file ID and exact pinned16-byte token. Never substitute count/identity revisions, file timestamps, a different connection's data_version or a text hash.
- [ ] Fetch/project only missing eligible IDs, at most500 per batch, on the same pinned connection. Missing/invalid tokens use exact uncached reads, not an INNER JOIN that loses rows. Invalid consumed metadata remains an error, not a cached empty value.
- [ ] Retain one immutable exact-text entry per file with conditional replacement. Capture epoch/previous entry before building; an intervening clear/publisher prevents stale builders from undoing it. A detached correctly tagged old-snapshot string remains valid to that reader. Tokens are not ordered.
- [ ] Defaults:200000 rows and128MiB charged retained allocations. Charge strings, IDs/tokens/entry/container allocations rather than UTF8 payload only; expose retained and transient/build accounting separately. Oversized/zero-budget requests remain exact uncached results. Do not claim a hard total-RSS/input-JSON bound.
- [ ] Avoid scan-wide LRU thrash: retain a bounded stable subset, replace retained IDs conditionally, bypass new admissions once full during a scan. Allow an explicit bounded working-set reset between scans; no continuous eviction as each subsequent parent row arrives. Keep this policy/tested limitation explicit.
- [ ] Check cancellation around SQL/projection and before batch admission; no DB/parsing work while holding the cache lock. Valid earlier chunks may survive cancellation, but incomplete chunks and child snapshots may not be published.
- [ ] Tests cover Unicode charge, zero/tiny/oversized capacity, two over-capacity full scans retaining useful hits, concurrent old/new readers, clear during build, errors/cancellation, and cache pressure never truncating results.

## Task 3: Service and identity integration

Parent files: `desktop_service.py`, `search_identity.py`, `tests/test_keyword_refinement_service.py`, relevant `tests/test_search_identity_cache.py` / `tests/test_search_identity_independent.py`, benchmark guard/verifier only when needed.

- [ ] Preserve full-parent signature validation. Accept exactly supported identity histories1-6 or1-7, inspect one beyond the head (LIMIT8), and keep genuine v5/future/malformed fallback. Metadata-only updates must not cause full identity recapture.
- [ ] Retain blank/no-positive short-circuits. For positive cacheable queries, light SQL reads eligible a.id plus LEFT JOINed revision. **Do not unconditionally read a.file_name/d.duration_ms on cache hits:** the covering-index diagnostic proved those unused columns cause seconds of work. Select live name/duration only for explicit sorting; cold/miss projection reads live filename with its other inputs on S. Keep all original filter predicates, including necessary details joins.
- [ ] On untrusted schema use the accurate uncached route. Never migrate from a query reader. Preserve parent order, score/signature bytes, scope counts, projection/origin diagnostics, persistence and commit-before-publication semantics.
- [ ] Instantiate/clear the cache per DesktopService and retire it on close. Trigger-driven freshness, not import/indexer callback clears, covers mutations. Existing personal backup payload stays unchanged; no unsupported live database replacement is introduced.

## Task 4: Evidence and promotion

- [ ] Use memory/small fresh SQLite fixtures for low-level tests; only bounded service/native integration needs full initialization. Run red/green and retain failing logs without weakening assertions.
- [ ] Regress real writer paths:100-path metadata batch,16-record classification batch, same-ID reimport, filename-only edits, deleted/missing details, rollback and commits between read pin and heavy fetch. Verify sparse updates fetch only changed/missing eligible projections, even while other rows are indexed.
- [ ] Verify v6 direct-query fallback and v6/v7 identity reuse; native/Python migration parity; personal-filter restore and coherent closed-service backup/reopen behavior.
- [ ] Update strict benchmark guard for the new canonical in-memory schema probe only if necessary, never disable isolation. Use a new pinned owned QA clone and preserve source/model/vector/code before/after proofs. Account for schema7 changes explicitly: take invariant inputs after the intentional clone-only migration, retain a separate migration receipt and compare source unchanged.
- [ ] Measure complete-parent cold/warm, sparse-update and over-capacity behavior with exact row/provenance equality and actual cache SQL/projection counters. At least20 warm samples for p95 decisions. Do not run measured tests alongside builds/heavy suites; report Python-service versus packaged IPC boundaries and remaining matching/writer costs.
- [ ] Independent review before new App+Worker packaging. Update worker schema expectation only for a real new schema7 candidate. Preserve old0445/old data and keep all original/GUI/DAW/manual/full-quality gates open.

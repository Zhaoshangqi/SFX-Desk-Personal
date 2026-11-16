# Keyword projection cache verification

Parent plan: `../superpowers/plans/2026-09-09-keyword-projection-cache.md`. R2 progress only; all57 acceptance rows and R3-R9 remain. Original application/index/audio, old0445 preview and existing user data are untouched. No desktop, browser, GUI, DAW, OLE, clipboard or physical dragging is controlled. All mutations below are owned synthetic fixtures or explicitly cloned benchmark inputs.

## Implemented boundary

Schema7 appends per-file random16-byte revisions and six shared SQLite triggers. Python/native startup atomically upgrades supported owned databases; head7 does not reseed the catalog. The original v5/v6 SQL prefix remains unchanged. Identity caching accepts exactly supported v6/v7 histories and retains its separate identity token semantics.

Positive scoped keywords use the same pinned transaction for live eligibility/revision reads and miss-only metadata projection. Cached values are exact projected text, not metadata JSON, query results, eligibility, tokens or lowercase copies. Default retention is200000 rows and128MiB of charged retained allocations; oversized/zero-budget/untrusted reads return exact uncached text. A stable bounded subset avoids sequential-scan eviction thrash. This is not a hard process-RSS or input-JSON/parse-memory limit; projected-build and working-set accounting are separate diagnostic values.

Original grammar, parent order/component-score bytes, filters, explicit sorting, cancellation and commit/publication rules remain unchanged. Blank/no-positive paths remain metadata-free. Initial pre-pin path-root resolution and later live page hydration retain their previous boundaries; this does not newly promise every displayed field is one historical snapshot. No backup-format change or unsupported live DB replacement feature is introduced.

## Evidence to date

- Cache TDD red `.cache/keyword-projection-cache-red.log`:14 missing-module setup failures. Constructor green:4 passed. First complete cache green `.cache/keyword-projection-cache-first-green.log`:18 passed3.44s.
- Expanded cache and integration red `.cache/keyword-projection-integration-red.log`:33 passed/two expected failures (v7 identity not reused, missing service cache),30.99s. Cache cases include Unicode budgets, stable over-capacity reuse, invalid/missing revisions, malformed/future histories, temporary shadows, clear/cancel, old/new pinned readers and conditional publisher replacement.
- Integration green `.cache/keyword-projection-integration-green.log`:92 passed29.31s across cache, both identity suites and service keyword refinement. No new model calls on the scoped keyword route.
- Migration worker Python107 passed25.37s and Rust41 passed, format check passed; parent read `.cache/keyword-schema-task1-python-final.log` and both Rust result logs. Parent native broader regression `.cache/keyword-projection-native-regressions.log` completed198 passed/three explicit ignores, exit0. These precede the independent KP-02 startup-validation correction; not a claim of final corrected-schema acceptance.
- Writer regressions `.cache/keyword-projection-writers-recheck.log`:4 passed38.95s. Covers actual synthetic100-path `_scan_batch`, sixteen `_commit_vectors` classifications, imported same-ID refresh, personal restore/live favorite filtering, and benchmark mutation restoration. Initial writer run retained one test-import setup failure with three passes; corrected the explicit benchmark-test import only.
- Benchmark helper red `.cache/keyword-projection-benchmark-red.log`:two expected missing-helper failures. A combined later run had22 passes and one snapshot fixture failure: the test used DELETE journaling while trying to commit inside a read trace callback, whose exceptions SQLite suppresses. The fixture now explicitly uses WAL and an explicit project-call hook; it does not weaken production snapshot behavior. Focused rerun `.cache/keyword-projection-focused-final.log`:59 passed184.58s, preceding independent review corrections.

## Independent review corrections

`2026-09-09-keyword-projection-review.md` found three concrete P2 issues, no evidenced P1. KP-01 reproduced a retained-memory overshoot at the CPython integer dictionary21845-to21846 capacity transition (5920306 bytes retained versus5789586 budget); KP-03 reproduced missing irreversible retirement and cleanup-failure leakage. `.cache/keyword-projection-review-red.log`:five expected failures20.71s; `.cache/keyword-projection-review-green.log`:five passed4.73s after corrections.

KP-01 now computes, once per bounded capacity configuration, the actual same-runtime append-only integer-key container size for the maximum count possible under the minimum entry charge. Admission reserves this entire conservative container capacity; it does not guess a growth multiplier, copy the full live cache each batch, or remove/evict members. The probe contains synthetic IDs/None only, at most200000 entries; only its small numeric result is memoized. Probe/transient process allocation is not claimed within the retained-text bound. Two complete22000-row scans check every500-row admission batch and preserve stable hits.

KP-03 adds irreversible cache close, checked under the admission/scope lock; reusable clear cannot reopen it. DesktopService retires its cache before any other cleanup that may throw. Tests cover the pre-epoch proof window, build-time close, post-close scope and another cleanup failure. Correct detached results are allowed but no new retention after retirement. KP-02 (Python canonical v1/base FTS rejection parity) is being corrected in the migration worker's disjoint slice. Re-review and full corrected-code regressions remain open.

## Open gates

Independent review closure, final broader regressions and isolated full157518-parent20+ warm samples are pending. The updated benchmark records clone-only v6-to-v7 migration separately, preserves catalog/vector/model/source invariants, reports hit/heavy-projection counts, restores controlled sparse metadata mutations and tests over-capacity complete results. Small-fixture execution is proven, not full-scale acceptance. No cache performance improvement or250ms p95 pass is claimed yet. No new App/Worker is packaged or promoted.

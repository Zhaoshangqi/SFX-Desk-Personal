# Search identity cache regression correction

Continue the approved R0–R9/all-57 plan. The previous turn was concrete progress: a fresh package, final regressions and measured attribution demonstrated a real browse/keyword regression and correctly prevented package promotion. This increment fixes that regression; it does not replace the full product objective with cache work.

## Evidence and design

The experimental tree package adds complete-member identity reads/signatures to every accepted query. On the owned 157,738-row catalog, browse median regressed 333.7→1,614.9 ms. Source profiling attributes 1.774 of 2.539 instrumented seconds to identity capture. Preserve complete ordered results, original search-to-save identity, strict parent scope, corruption checks, cancellation and exact v2 signature bytes.

Use the existing transaction-revision architecture, not a new-query `PRAGMA data_version` comparison across connections. SQLite documents data_version values as comparable only on the same connection: https://www.sqlite.org/pragma.html#pragma_data_version. A dedicated schema-6 identity singleton has a random 16-byte SQL token. INSERT, DELETE and actual changes to ID/library/path/size/mtime rotate the token within the modifying transaction. History/favorite/descriptive changes do not. REPLACE insertion must rotate it even with recursive delete triggers disabled. The random token avoids rollback/revision-counter reuse; the accepted search reads both token and members in the same pinned catalog transaction.

A service-owned bounded immutable NumPy cache stores sorted IDs and their existing 32-byte signatures. Exact token and trusted schema are required for every cache hit. Missing/malformed revision state or missing/modified trigger definitions fall back to original uncached capture, never to cached assumptions or schema repair in the query path. Cache misses fetch only missing IDs in bounded batches and merge outside the narrow cache lock. Never keep a catalog transaction or source path dictionary alive between requests. Returned bytes are detached from cache eviction. Oversize sets still receive complete signatures without exceeding retained cache bounds.

Native and Python share the schema script; update native head and explicit validation to 6, retaining strict validation of schema-5 count tokens during upgrade. Old packages/data remain untouched; existing original indexes are read-only. New startup migration applies only to owned data. No installations, GUI, clipboard, app/DAW launch, desktop control, original JS execution, or C-drive writes. Tests use E-drive owned synthetic/QA data only.

## Steps

| Step | Status | Evidence |
|---|---|---|
| 1. Freeze cache and migration contract | completed | Existing shared schema/count revision architecture inspected; design fixed; independent review continues alongside implementation |
| 2. Implement tested revision cache | completed | Parent 90 cache/catalog and native 32 database cases pass; independent 15 adversarial races pass on matching hashes; alias/schema/clear gates corrected |
| 3. Verify frozen build and protocol | completed | Final 97-file manifest matches fresh 0145 App/Worker; frontend 629/native 172+3 ignored, actual CLAP/tree/history/clip protocols pass; no promotion |
| 4. Finish regression and latency | completed | Backend 171 and both actual package comparisons complete; balanced warm browse 582.7→624.6ms and first browse 616.8→842.7ms; all checked first pages/counts match |
| 5. Record acceptance and remaining gates | completed | Final acceptance/readback receipt verifies 97 source files, current binaries, eight preserved binaries and surviving exact audio; README/usage/full-plan updated; full R2–R9/all57 remains active |

## Required checks

While the long backend fixture suite continues, the fresh final build and actual packaged protocol checks may execute against the frozen sources. Move these protocol checks into Step 3 so the plan has one active verification phase; Step 4 remains the final measured latency disposition, and Step 5 cannot promote or finalize evidence until all required results return. The first full native run caught an additional inline future-version fixture at version 6; its test-only constant moved to 7. The final manifest and `0145` build supersede the pre-adjustment `0140` candidate.

The frozen build/protocol phase has returned successfully. The already-running broader backend suite is explicitly carried into Step 4 beside the catalog measurement, not counted as passed or restarted. Native 172 plus three ignored and frontend 629 are final successful runs; the actual package has schema 6, real model/exact-clip checks, three model-free tree Workers and ten history fault/recovery Workers. Step 5 still requires the broader suite's actual terminal result and final readback.

Broader backend returned 171 passed in 1515.18 seconds. The sequential packaged sample still has a 340→625 ms browse median and a large metal tail, although door/wind/boom and save overlap improve. Raw traces also show within-run step changes in both packages, while warm source profiling attributes only 0.103 instrumented seconds to cached capture. Do not assume the remaining gap is all cache code or weaken correctness to chase a noisy sample. Step 4 adds an ABBA-balanced interleaved comparison of the same two actual Workers after the other suites finish. Preserve both reports, first-request timings, lifecycle checks and limitations; promotion remains unproven.

Independent review demonstrated that `UPDATE OF id,...` misses rowid aliases and that current DDL equality cannot detect a drop/mutate/recreate interval. The implementation now uses a broad UPDATE trigger with the identity-only predicate and keys reuse on both the random identity token and `PRAGMA main.schema_version`. Any observed untrusted state retires the cache and advances a publication epoch. Parent six review RED cases and four schema-gate RED cases were corrected; an independent 15-case real WAL/barrier review passes. The first service test used an incomplete alias observation shim; it was replaced by actual SQL tracing and demonstrated six extra member SELECTs before service integration, rather than treating the false-green shim as proof.

- Repeated/subset/reordered requests produce byte-exact signatures without repeat member SELECTs when identity revision is unchanged; partially new scopes read only missing members.
- Every identity column, insert/delete/replace, rollback then different update, WAL old-reader/new-writer, and same-count rebinding invalidates or remains snapshot-consistent. Metadata-only/history writes keep the cache valid.
- Modified/missing trigger, malformed/missing singleton, legacy schema, incomplete/nontransactional observation and catalog replacement must not enable stale reuse. Cache clear/eviction, oversized scopes, cancellation and racing publishers cannot mutate prior snapshots or expand scope.
- Query, save, durable restore and live page validation use the same signature contract. Existing corruption/receipt/parent tests remain unchanged except explicit schema-version expectations.
- Measure first cold and warmed browse/keyword times and full result/count equality, not only microbenchmarks. Do not claim semantic quality, scan concurrency or original same-machine parity from keyword samples.

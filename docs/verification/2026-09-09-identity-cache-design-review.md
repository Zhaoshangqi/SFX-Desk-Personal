# Identity-cache regression design review — 2026-09-09

The design-review sections below preserve the initial schema-5 inspection and its original execution boundary. The appended independent-test receipt records the later schema-6 implementation review; it supersedes the earlier statements that no WAL tests were run or that this note was the only authored file.

## Disposition and boundary

**Conditional approval of the cache approach; address the two demonstrated invalidation holes below before acceptance.** Concurrent publication and migration compatibility also require focused tests. This reviews the design and current source, not the parent's eventual implementation. R0–R9/all-57 remains unchanged; neither this review nor the previous benchmark's `passed` field approves a package.

Read-only source inspection, existing report inspection, and two small Python `-B`/in-memory SQLite probes only. No Git, GUI, installs, broad suites, application launch, original D-drive access, or deliberate C-drive writes. The sole authored workspace file is this note. No cache implementation was duplicated. Probes used Python's SQLite 3.45.1, not the native bundled SQLite; native parity remains a test obligation.

The currently inspected implementation still has schema head 5 and uncached capture. The parent's current plan is `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-09-search-identity-cache.md:1`. Existing profiling attributes 1.774 of 2.539 instrumented seconds to capture, with 157,788 member hashes: the 157,738 accepted members plus first-page validation. This is existing evidence, not a benchmark rerun (`E:\zhaoshangqi\AI\soundseeker-model-kit\reports\search-tree-catalog-profile-2026-09-09.json:1`).

## Findings and required decisions

### P1 — `UPDATE OF id,...` does not cover SQLite rowid aliases

`audio_files.id` is `INTEGER PRIMARY KEY AUTOINCREMENT`, hence an alias of the rowid (`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\migrations\0001_initial.sql:17`). An update through `rowid`, `_rowid_`, or `oid` changes `id` without firing an `UPDATE OF id,library_id,path,size_bytes,modified_ns` trigger. The probe returned `new_id=2` for all four spellings; only the `id` spelling rotated the token.

With a warm cache, a saved result containing the removed old ID could therefore pass full cached identity validation. A removed member outside the requested page need not encounter `_record`'s missing-row check. Valid DDL and a fresh transaction token do not fix this hole.

**Action:** prefer `AFTER UPDATE ON audio_files` with a `WHEN` predicate comparing only the five old/new identity fields using null-safe `IS NOT`. Alternatively include all three rowid aliases explicitly in `UPDATE OF`. Keep unconditional INSERT and DELETE rotation. The broad UPDATE trigger with an identity-only predicate does not invalidate for metadata-only changes or identity no-ops.

**Test:** warm the cache, mutate each alias, then require old-member save/restore/refinement to fail, including an off-page member. Test `UPDATE OR REPLACE` through an alias as well. Assert ordinary metadata updates and `SET id=id` retain the token.

### P1 — Current DDL equality alone cannot establish uninterrupted trigger coverage

Demonstrated sequence: warm revision A; drop the identity-update trigger; change `modified_ns`; recreate the identical trigger definition; next query sees A and identical valid DDL. The probe confirmed both equalities. SQLite's `schema_version` changed, so this sequence is detectable without scanning members.

**Action:** cache generations must include a schema-change fence read from the same pinned `main` catalog transaction, in addition to the identity token. Revalidate expected DDL and retire old entries on a schema-cookie change. DDL validation only once per service, or a key consisting only of the token and a hash of current DDL, is insufficient. Any observed trust failure must clear/fence prior reusable state; do not merely bypass it for one request and revive it when the same token becomes trusted again.

Schema-cookie invalidation on DDL is acceptable: the non-invalidation requirement concerns metadata/history DML, not schema changes. Do not substitute cross-connection `PRAGMA data_version` or database mtime for the identity token.

**Trust boundary:** coherent SQLite backups preserve both the token and the corresponding identities; restoring an exact old snapshot is not inherently unsafe. A modified backup whose mutations went through intact triggers rotates its token. Arbitrary replacement/import that supplies stale tokens or rewrites schema cookies is outside that provenance guarantee. A supported replacement operation must quiesce readers, retire the service cache, and migrate/validate the owned destination before new use; alternatively restart the service. Do not claim current DDL/token inspection authenticates hostile or trigger-bypassing database rewrites. No supported whole-catalog restore adapter was identified: `PersonalBackup.restore` replaces personal tables, not catalog identities (`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\personal_backup.py:417`). Do not invalidate on that personal restore merely because its name contains “restore.”

**Test:** drop/mutate/recreate entirely between two cache accesses; observed-invalid then repaired with the old token; malformed token/DDL fallback; coherent old-backup replacement and subsequent mutation. Keep all fixtures owned and isolated. Do not test live filesystem replacement of a catalog with active WAL readers as though it were a supported SQLite restore protocol.

### P1 design gate — Publish an immutable generation, never mixed-generation chunks

An old WAL reader can hold A while a writer commits B and another reader publishes B. If the A reader subsequently merges its misses into a shared “current” map without checking the captured generation, B becomes contaminated. A cache reset during an in-flight build creates a similar race. Query and maintenance lanes can reach this code concurrently; existing autosave concurrency coverage uses a synthetic query dispatcher, not a real signature-cache race (`E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_concurrency.py:84`).

**Action:** retain a local immutable generation reference for the entire capture/validation operation. Read schema identity and token through the caller's already-pinned connection; do not reopen the catalog. Fetch/hash/merge misses outside the publication lock. Under the lock, publish only against the captured generation/epoch, or discard the candidate if superseded. Never relabel old data with a newer token. A clear/trust-failure operation should advance an epoch so late builders cannot republish into cleared state. A slow reader must still return its own snapshot-consistent bytes even when its publication is discarded.

Capture failure/cancellation may retain individually verified entries if explicitly designed that way, but must never publish missing/partial data as complete. Cache publication is not request acceptance: it must not invoke the request commit gate or publish/evict search sessions. Keep checkpoints on both hit assembly and miss work. Do not hold the cache lock during catalog reads, NumPy merge, node chunk writes, or durable save commit.

**Test:** deterministic barriers for old-A/new-B publication order, same-token disjoint misses, concurrent clear, missing member halfway through capture, cancellation, and a real service query overlapping a blocked save. No sleeps as the sole race oracle.

### P2 — Native migration is shared SQL, but version and validation adapters are explicit

Native already includes the Python desktop SQL verbatim; there should not be a second, diverging schema-6 DDL copy (`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\mod.rs:5`). Its validator parses `CREATE ... IF NOT EXISTS` declarations and migration-record separators, and compares tokenized DDL. Append a version-6 section in the existing style; exercise that actual parser, not just Python executescript.

At `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\mod.rs:187`, count-token validation currently runs only when `version == SCHEMA_HEAD`. Raising the constant alone stops validating schema-5 count values before upgrading. Preserve count validation for `version >= 5`, and independently require identity validation for `version >= 6`. The parent's plan already calls out this requirement.

The trusted cache gate needs the expected main-table/trigger definitions, applicable migration state, exactly one singleton row at id 1, and an actual 16-byte BLOB token. Checking trigger names, declared BLOB affinity, or `SELECT ... WHERE id=1` alone is not enough. Use cheap bounded schema/singleton inspection, not full-catalog integrity scans per batch. Distinguish untrusted acceleration state (uncached fallback) from an unreadable/corrupt catalog or missing requested identity (existing typed fail-closed error). Fallback must not repair schema or catch cancellation as an ordinary cache miss.

Python `initialize` currently executes the whole script without an explicit encompassing migration transaction (`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:41`). Do not infer native-style rollback guarantees from that path. Require malformed/partial schema-6 initialization to remain uncacheable; if atomic Python migration is claimed, test the actual initializer's failure behavior. Repeated successful initialization must preserve the token, not reset it on every service start.

## REPLACE, rollback, and WAL conclusions

- **INSERT OR REPLACE:** with recursive triggers OFF, unconditional AFTER INSERT rotation covers both same-identity replacement and a UNIQUE-path conflict deleting another row. Do not rely on the implicit DELETE trigger and do not turn recursive triggers ON globally to solve this cache problem. The in-memory probe confirmed same-identity replacement rotates.
- **UPDATE OR REPLACE:** an identity-changing update must rotate even if another row is implicitly deleted. The full-schema probe confirmed ordinary path-conflict replacement rotates and leaves one row. Add alias cases from the P1 finding.
- **Library replacement/cascade:** with foreign keys ON and recursive triggers OFF, the full-schema probe confirmed replacement of a library deletes its files and the file DELETE trigger rotates the token. Keep a native test of this setting combination. Do not attach the identity token to vector-generation cascades.
- **Rollback/savepoint:** the token rolls back with the rows. The probe confirmed restoration of the original token and a different random token on a later distinct mutation. If the cache API accepts writable caller transactions, token reads must be fresh for each operation, including after rollback-to-savepoint; an earlier transaction-local observation is not perpetual validity. Production `catalog_read` uses query-only connections.
- **WAL:** the existing `catalog_read` begins and pins a snapshot before yielding (`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_tree.py:86`). Preserve that property. Old and new readers may legitimately see different tokens; neither is authoritative for the other's members. No live WAL probe was run in this review.

## Exact adapter inventory for the parent

These are routing/version touchpoints, not instructions to duplicate implementation across files.

| Source adapter | Required treatment |
| --- | --- |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_schema.sql:1` | Append standalone version-6 singleton and identity triggers; preserve versions 2–5 and count/vector revision responsibilities. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\mod.rs:7` | Head 6, identity-token validation, version-5 count preflight, shared-DDL parser compatibility. No duplicate native SQL chain. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:41` | Inspect initializer behavior for the promised migration/fallback contract; no unconditional token reseeding or query-path migration. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:42` | Own one bounded cache and inject the same instance into SearchTree. Cache lifetime must not outlive its catalog ownership. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:317` | New-query complete ordered signature capture, using the existing accepted-query catalog transaction. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:154` | First-page and subsequent live-page validation; use the supplied connection where present. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:183` | Durable restore validates every member before session publication, not only requested page. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:225` | Full parent validation for live and durable refinement; never skip out-of-page members. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_tree.py:122` | Shared capture/validation integration, with unchanged uncached bounded-batch fallback and exact v2 encoder. Keep direct standalone callers compatible. |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_tree.py:408` | Save validates original accepted signatures with a fresh catalog transaction and the injected cache; never recapture them as new snapshot authority. |

Do not change the snapshot signature format, IDENTITY_VERSION, node checksums, parent bindings, receipt/idempotency semantics, capacities, ranking, or result membership. `SearchSessions.prepare_rows` already enforces detached bytes of exactly 32 bytes/member (`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_sessions.py:66`). Standalone tree tests intentionally use minimal legacy catalogs and a narrow SQL probe; preserve their uncached default rather than forcing migrations into them.

## Focused test and verification checklist

**New cache-focused coverage** — parent-owned test file, for example `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_catalog_identity_cache.py:1` (proposed, not created): exact bytes versus uncached v2 for cold/warm/reordered/subset/partial misses; every identity field including mtime 0→nonzero; all aliases; INSERT/DELETE/REPLACE; no-op and metadata/history writes; missing/malformed singleton and trigger/table DDL; unpinned connection handling; schema-cookie gap; rollback/savepoint; WAL generations; publication races; clear/eviction/oversize; cancellation and incomplete captures. Test genuine schema-5 fallback without calling `DesktopService`, which initializes/migrates its database.

**Existing identity integration** — rerun or extend only selected cases initially:

- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_storage_faults.py:156`: bounded selected-member fallback and byte-exact v2/invalid-identity cases. The `CatalogProbe` accepts only original member SELECTs; do not make it pretend to be a trusted schema-6 connection.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_backend.py:102` and `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_integration_review.py:68`: warm-cache off-page rebinding/deletion, query-to-async-save, restore without partial publication, full durable/live parent scope, and unchanged receipt retries.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_independent_review.py:107`: accepted identity cannot be reassigned at save; keep persisted signature bytes immutable.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_catalog_locking.py:1` and `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_tree_concurrency.py:84`: pin-before-yield, cancellable busy waits, and real cache/query/save overlap.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_snapshot_publication.py:6`: cache work must not alter acceptance, expiry, eviction, or cancellation publication gates.

**Version-sensitive adapters/tests that otherwise fail or test the wrong schema:**

- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_catalog_status.py:17`: its version-5 fixture currently means “entire DESKTOP_SCHEMA.” Distinguish exact legacy-5 SQL from head-6 SQL; update the full-chain expectation at line 114. Preserve actual schema-5 coverage rather than blindly renaming it to 6.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\tests\database_migration.rs:105`: legacy range currently 1–4; add populated/empty 5→6, head expectations, idempotent token preservation, and a failure at version 6. Retain older rollback coverage if useful. The “future 6” fixture at line 209 must become future 7.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\tests\database_hotpath.rs:91`: future-version fixtures also occur at lines 233 and 259; move those to 7. A deliberately invalid version-5 timestamp remains a valid corruption test and need not be mechanically changed.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\tests\database_hotpath_review.rs:22`: future-version fixtures also occur at line 234; move them to 7. Add or adapt the migration-failure trigger at line 207 to cover the new head. Add bad identity BLOB/singleton/trigger tests and pre-upgrade bad schema-5 count values with no partial mutation.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:355`: the helper test inserts “future 6”; update to 7.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\verify_packaged_worker.py:148`: asserts schema version 5; the new candidate requires 6 and should verify the identity singleton. This review did not run the packaged verifier.

**Performance acceptance:** the existing `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_search_tree_catalog.py:1` compares first-page rows and complete counts, not every ordered member/signature, and has no latency pass/fail gate. Keep it for same-catalog paired timing, but supplement with full ordered snapshot/signature equality and explicit latency disposition. Record first cold capture separately from warmed browse, warmed keywords, partial misses, and query/save overlap. Warm identity SQL/hash calls should be zero for already-cached members; cheap token/schema checks remain expected. A changed revision still requires full requested-member verification.

The immutable NumPy plan is suitable for bounding retained memory: int64 IDs plus 32-byte signatures are 40 bytes/member, about 6.02 MiB for this catalog before array/object overhead. Each complete returned signature byte string is another 4.81 MiB and is intentionally unavoidable. State retained-cache and concurrent-build peak budgets separately; an oversized scope must bypass retention or evict entries, never truncate accepted signatures. Existing broad acceptance, builds, real-scale timings, native execution, source-audio listening, and R9 gates remain parent-owned and unverified here.

## Independent implementation-test receipt — 2026-09-09

**Result: 15 passed in 8.01 seconds, pytest exit 0; no failures or new production issues observed in this bounded run.** The current implementation was inspected before running. All seven recorded input hashes were identical immediately before and after execution. This is a passing correctness receipt for these cases, not proof of the remaining strict-schema/native gates, integration, latency, or R0–R9/all-57 acceptance.

Authored only `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:1` and this existing review note. No production or parent-test edits. Ran only the new file, not the parent's cache/catalog tests or any native/broad suite. Fixtures use six synthetic catalog rows, in-memory connections, and owned E-drive SQLite/WAL files. No Z-drive fixtures, source-audio access, GUI, installs, or application launch. No deliberate fault was patched into production; the parent's reported six RED cases are not represented as this reviewer's executions.

### Execution

- Runtime: `E:\zhaoshangqi\AI\soundseeker-model-kit\.venv\Scripts\python.exe`; Python 3.11.9, SQLite 3.45.1, NumPy 2.4.2, pytest 9.0.2.
- Working directory: `E:\zhaoshangqi\AI\soundseeker-model-kit`.
- Environment: `PYTHONDONTWRITEBYTECODE=1`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, empty `PYTEST_ADDOPTS`, `PYTHONPATH=E:\zhaoshangqi\AI\soundseeker-model-kit\src`, and `TEMP`/`TMP` set to `E:\zhaoshangqi\AI\soundseeker-model-kit\.tmp`.
- Unique, previously nonexistent pytest basetemp: `E:\zhaoshangqi\AI\soundseeker-model-kit\.tmp\identity-independent-9549bda09c0441e888a3e2867abe9af6`. No existing temp directory was reused or recursively deleted by this reviewer.
- Command: `E:\zhaoshangqi\AI\soundseeker-model-kit\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp E:\zhaoshangqi\AI\soundseeker-model-kit\.tmp\identity-independent-9549bda09c0441e888a3e2867abe9af6 E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py -q -rA` (the executed invocation used the equivalent workspace-relative executable/test paths).

### Coverage and actual outcomes

The barriers intercept only the instance's `_retain` entry after real miss SQL/hashing. They then invoke the real production `_retain`/CAS code. Each reader owns a real catalog connection and compares returned detached bytes against uncached v2 signatures from that same pinned transaction. Thread ordering uses events, not sleeps; eight-second waits are failure bounds, and all threads are released and joined in cleanup.

| Cases | Test / evidence | Outcome |
| --- | --- | --- |
| 2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:153` — cold A and partially warm A pause before retention; a writer commits B and another connection publishes B; late A returns its original bytes without displacing B's warm entries. | PASS |
| 2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:172` — same-token disjoint misses, either publication order, reordered/duplicate requested IDs; subsequent union fills at most one missing batch, then reads no member rows. | PASS |
| 2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:193` — explicit clear or observed missing-trigger trust failure occurs while an older builder is paused; stale builder returns snapshot-correct bytes but cannot republish. Trust-failure mutation preserves the raw token; repaired DDL subsequently captures the new identities. | PASS |
| 1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:225` — same cache receives a genuine schema-5 catalog with different identities; every request is uncached, existing cache retires, no migration/repair occurs, and returning to the original schema-6 catalog is correct. | PASS |
| 1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:243` — coherent SQLite backup replaces an advanced owned catalog after reader connections close; old identities and token restore correctly, then a fresh mutation rotates the token and returns new signatures. | PASS |
| 3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:267` — `UPDATE OR REPLACE` through `rowid`, `_rowid_`, and `oid` with recursive triggers OFF rotates the token, preserves the correct replacement signature, and rejects the removed ID. | PASS |
| 2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:288` — library DELETE and INSERT OR REPLACE cascade with foreign keys ON / recursive triggers OFF; file deletion rotates the token and stale members fail closed. | PASS |
| 1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:311` — both A and B pause before publication, A wins first, B still returns B's exact snapshot; subsequent current-reader capture warms safely. | PASS |
| 1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:329` — a two-row/80-byte cache evicts while another builder is paused; prior detached bytes remain unchanged, arrays remain non-writeable, and late publication cannot displace the winning warm entries. | PASS |

CAS losing a publication can discard otherwise valid new entries. The tests intentionally allow a later miss/refill rather than demanding that every concurrent builder's entries be retained or that the newest transaction always wins retention. This is a bounded-cache efficiency consideration, not an observed correctness failure: each caller still gets its own exact signatures, and no mixed generation was observed.

### SHA-256 before / after

Every digest below was measured twice around the test process and matched; the same value represents both measurements. These are the recorded inputs, not a claimed hash manifest of the complete transitive import graph.

| Input | SHA-256, before = after |
| --- | --- |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_identity.py:1` | `3076cee3b725b04f4cf60fdfb2a54628b8d8354549db5038970f324c78f92a87` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_tree.py:1` | `eab3b64eafe4bb4f9332ec766cb99aa3e97647fe1fc533d60d6313e0f199ad81` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_schema.sql:1` | `355d2e52e746c0f18e2ca9169e94f4bc3a999c97383ca6c4497e74be0ca457d5` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:1` | `6c84ed6ef02bb1bc6183db5c164a096c5f5d49bf2cec4d1ebdd14d2b3985f0ea` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\migrations\0001_initial.sql:1` | `75d2b20eb5d4cca016924e16fd971302c3839f00ad8554488aa7ef0612257778` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_catalog_status.py:1` | `1bd4386492edc35ed7aff0858867e0df124e7e24fd8864cb892cdccfc7fc7c69` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_identity_independent.py:1` | `15b62cebb7b328d2f7e73df5d18f0b92a1f1df5bc245532c8e127158c2c4d209` |

Further native migration/token-gate checks, service/tree integration, package verification and real-catalog performance remain parent-owned. This receipt does not promote a package or close the broader plan.

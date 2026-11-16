# Search-scope benchmark reuse audit — 2026-09-09

## Decision

**Do not run the unchanged harness against the current service.** Its CLI remains valid, but its SQLite allowlist rejects the current history journal during service construction and, after that is corrected, rejects IdentityCache's `:memory:` schema probe. These are static call-chain findings, not reproduced benchmark failures. Make the bounded harness corrections below in a separately authorized change, then run only after the parent's profiling/testing and QA-data writes finish. Do not bypass guards or stub out identity/history to obtain timings.

This is a read-only code audit plus this one document, not a performance investigation or acceptance run. No service, benchmark, tests, profiler, database connection, model, original cachedJS, GUI, browser, desktop, DAW or clipboard operation was launched. No installation, branch or commit was performed. Applicable on-disk `AGENTS.md` files were checked in the workspace ancestry and relevant source/script/document scopes; none were found in addition to the supplied global instructions. The authorized master plan remains authoritative: **R0–R9 and all 57 acceptance rows are unchanged; R2 remains in progress.**

Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit`. Paths are relative to this root; unprefixed Python/SQL filenames mean `src/sfx_model_kit/`, and bare line references mean `scripts/benchmark_search_scopes.py`. Parent edits can supersede these line numbers/findings; recheck the small source fingerprints before reuse.

## CLI, fixed paths and deferred command

`scripts/benchmark_search_scopes.py:583` supports only `--label` (default `r2-scopes`, report metadata only), `--samples` (integer, default/minimum **20**, no upper bound), `--qa-data` (must match the one fixed absolute path), and argparse help. There is no output-path, baseline, owner, concurrency, model-root or cold-run option.

- QA root: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\search-catalog-22a39e643fe8490982f002834d24776d\data`; primary database: `app.sqlite3` beneath it.
- Owned vector roots permitted by the harness: that QA root and `E:\zhaoshangqi\AI\soundseeker-model-kit\portable\SFX Desk Personal\data`. Matrices are read-only; the latter root is **not** a permitted database/write target.
- Required model directory, although inference is forbidden: `E:\zhaoshangqi\AI\soundseeker-model-kit\portable\SFX Desk Personal\resources\models`.
- Output: existing `E:\zhaoshangqi\AI\soundseeker-model-kit\reports\search-scopes-<UTC YYYY-MM-DD-HHMMSS-microseconds>-<pid>.json`, exclusively created. The label does not choose its filename.
- Filesystem-only checks found the local venv interpreter, QA database/history journal, model directory, personal-data directory and reports directory. `search-tree.sqlite3` was absent in this QA root; this is not a failure because the tree store is lazy. Checked directory ancestry showed no reparse links. Database contents/schema, fixture counts, model dependencies and vector artifacts were deliberately **not** inspected or executed; historic 157,738/157,518 counts are not current-run evidence.

Exact CLI-supported invocation, **deferred until the corrections and exclusive-use gate are satisfied**; this is not a claim that the unchanged script currently passes. Use a dedicated PowerShell process so these temporary environment settings do not affect the parent's session. Retain the parent's chosen BLAS/OpenMP settings; do not invent new thread counts for this comparison.

```powershell
Set-Location -LiteralPath 'E:\zhaoshangqi\AI\soundseeker-model-kit'
$qa = 'E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\search-catalog-22a39e643fe8490982f002834d24776d\data'
$env:TEMP = $qa
$env:TMP = $qa
$env:TMPDIR = $qa
& 'E:\zhaoshangqi\AI\soundseeker-model-kit\.venv\Scripts\python.exe' -B -s 'E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_search_scopes.py' --label 'r2-scopes-schema6-20260909' --samples 20 --qa-data $qa
```

No directory creation, dependency installation or benchmark execution occurred during this audit. Bytecode is disabled from interpreter startup; temporary-file destinations in the proposed command stay on E:. The harness itself sets `sys.dont_write_bytecode` and refuses subprocesses. It is **not read-only to QA**: initialization can migrate/create catalog objects, and reference searches write durable history. Do not point an older/schema4/5 service at this schema6 QA afterward.

## Required harness corrections — proposed only

| Finding / current source evidence | Minimal proposed change, without weakening production contracts |
|---|---|
| **Startup blocker: history database excluded.** `scripts/benchmark_search_scopes.py:259` permits only the raw QA `app.sqlite3` path and its `?mode=ro` URI. `desktop_service.py:74` constructs `SearchHistory`; `search_history.py:147` probes the existing `search-history.sqlite3` with `?mode=ro` (or creates it by raw path at line 156). The guard raises `AssertionError` before measurements. Its subsequent journal writes use `?mode=rw` at line 213 and projection uses the primary `?mode=rw` at line 140. Initialization can already have written QA before failing. | Extend the explicit allowlist only to the exact QA history raw path and its `ro`/`rw` URIs, plus the exact primary `rw` URI. Validate each disk target against its expected resolved QA path, including existing sidecar redirects. Keep every other disk DB and ATTACH/DETACH denied. Do **not** allow arbitrary QA SQLite files or substitute personal/original data. |
| **First nonempty-search blocker: IdentityCache probe excluded.** `search_identity.py:25` builds the expected schema with `sqlite3.connect(":memory:")`; the first capture (`desktop_service.py:318`, `search_identity.py:92`) reaches it. The allowlist rejects it with `AssertionError`, which is not the `sqlite3.Error` fallback handled at line 50. A fresh benchmark process cannot rely on a previously populated Python cache. | Allow the exact `:memory:` target as a separate, non-disk case, keeping the SQL authorizer. Do not prewarm it outside the guard, monkeypatch `trusted_revision`, or bypass signature capture/validation. |
| **History proof assumes synchronous projection.** `scripts/benchmark_search_scopes.py:457` hashes primary history immediately after references; line 533 compares it after refinement/paging. `SearchHistory` now projects asynchronously (`search_history.py:330`, `:344`). Late reference commits can falsely fail this check; a deferred/failed journal event can also escape the primary-only hash. `DesktopService.close()` discards the returned close outcome (`desktop_service.py:625`). | Outside measured search intervals, record bounded `history.flush(timeout=...)` results after initialization, before the line-457 baseline and before the final history comparison/close. Require `drained`, `countsKnown` and `projectorStopped`, zero pending/failed/in-flight, and no diagnostic. Include the exact journal's event/receipt state in the before/after history proof, and assert reference receipts committed. Preserve normal timed enqueue/hydration and all existing no-history assertions; do not turn history into a no-op. |
| **Safety preflight misses active rendering.** The preflight checks active `ai_jobs` only (`scripts/benchmark_search_scopes.py:102`), but `LayerStudio.__init__` marks `render_jobs` in `running`/`cancelling` as interrupted (`studio.py:214`). Those jobs are not in `catalog_state()` hashes. | Before service construction, also reject existing active render jobs via read-only catalog SQL. If the table is absent, handle its absence explicitly rather than treating it as an active job. Retain the index-job rejection. Require no competing QA user/worker; a preflight query is not an exclusive ownership lock. |
| **Evidence manifest predates current search contracts.** `SOURCE_NAMES` (`scripts/benchmark_search_scopes.py:29`) omits `search_identity.py`, `search_tree.py`, `search_history.py`, `request_context.py`, `retrieval_policy.py`, `search_personalization.py` and `catalog_status.py`. The catalog hash at line 100 omits identity-bearing `path`, `size_bytes`, `modified_ns`, migration/identity-schema state and FTS content. A `sourcesUnchanged`/`catalogInputsUnchanged` result cannot certify those inputs. | Extend the direct-helper source manifest; record and validate migration rows 1–6 and the trusted identity-schema contract, not merely a numeric max version. Include relevant identity and keyword-input evidence in the input manifest or narrowly label its coverage. Update `METHOD` to describe the history sidecar/projector and schema6 identity work. Do not label the old manifest a current full-source freeze. |

The first two changes unblock execution; the remaining corrections are needed before treating a new report as reliable scope/history/safety evidence. All are harness-only proposals; **no harness or production correction was applied here**. No `search-tree.sqlite3` allowlist expansion is needed for this script: `SearchTree.__init__` does not open/create it (`search_tree.py:170`); persistence opens it only through `_ensure()`/`_transaction()` (`:189`, `:222`). Adding tree coverage later needs a separately bounded exact-target guard.

## Families and exact sample accounting

Let `n = --samples` and `P = ceil(len(paths[0].ids) / 200)`. The selected first path has 401–10,000 members, so `3 <= P <= 50`. The six non-pagination families each make **one excluded primer plus n warm calls**; fixture setup is separately marked `kind=excluded` (`scripts/benchmark_search_scopes.py:431`). Fixture selection is deterministic by descending group size then ascending key, but pools cycle if fewer than n fixtures exist. “20 warm samples” does not imply 20 different queries/filters.

| Family | Oracle / fixture | Default measured calls |
|---|---|---|
| `path-filter` | Indexed folder ancestry within a library; name sort; no filesystem traversal | 1 service-first-after-preflight + 20 warm |
| `combined-filter` | Library + UCS category + channels + inclusive middle-quartile duration interval; duration sort | 1 primer + 20 warm |
| `existing-vector-reference` | Active available mapped IDs, intersected with no/path/combined filter, excluding the reference ID; 20 evenly spaced distinct reference IDs | 1 vector-cache-cold-after-proof + 20 warm |
| `within-session-refine` | Full parent path snapshot intersected with a combination fixture; parent first page deliberately limited to 1 | 1 primer + 20 warm |
| `within-session-empty` | Disjoint parent/child path sets; global child must still have matches | 1 primer + 20 warm |
| `within-session-keyword-refine` | ASCII filename-derived token, detail FTS plus missing-detail fallback FTS, intersected with full parent; duration sort | 1 primer + 20 warm |
| `snapshot-pagination` | Full name-ordered first-path snapshot; 200-row sweep, then repeated first/second/tail/end/beyond-end offsets | 1 primer + `max(P + 5, 20)` warm = 20–55 |

Additionally: `3(n+1)+1` excluded parent setup calls (**64** at n=20); `5n` rejection calls (**100**: conflicting page, expired refine/page, missing refine/page, 20 each). Total service calls, including setup and expected rejections, are `14n + 11 + max(P+5,n)`, hence **311–346** at n=20. There are n read-only reference-vector proofs, outside timed calls. Rejection timings are aggregated into one `scope-rejection/warm` summary, not five separate p95s.

The script requires at least one meaningful path/combination fixture, nonempty strict refinement pairs, disjoint pairs and a keyword with inside/outside-parent witnesses (`:203`, `:213`, `:242`). References require at least n active available mapped IDs, 512-dimensional `clap-lora-v3` generations of exact expected byte size, in-range rows, an unambiguous newest reference generation, finite reference vectors with norm strictly between 0.98 and 1.02, and nonempty filtered non-reference candidates (`:300`, `:452`, `:603`). Failure here is a fixture/input failure, not a search-performance regression. Actual fixture/sample membership has not been generated in this audit.

## What a corrected passing report would prove

`ScopeBenchmark.measure` (`scripts/benchmark_search_scopes.py:350`) checks complete snapshot membership against an independently derived set, no duplicate IDs, exact total, correct page slice/hasMore, no warning, correct parent-scope metadata and read-only snapshot rows. It checks independently sorted full IDs for name/duration cases, hydrated metadata and scores against snapshot rows, and records complete ordered-row/ordered-ID SHA-256 plus the returned page's first 50 records. That “Top50” is page-local, not necessarily global Top50; parent fixtures return only one record.

- Nonempty refinement requires both matches beyond the parent's one visible row and global matches outside the parent that must be excluded. Empty refinement proves no global fallback. Keyword membership uses the same FTS corpus/grammar but does not call the production filter/search function to derive expected IDs.
- Reference ranking checks finite output scores, descending semantic scores and ascending ID ties. All active available candidates must survive the legacy/default no-policy path. Only reference vectors receive norm/content proofs; this is **not** an independent cosine-score/RRF oracle or a check of every candidate vector's health. Keyword refinement uses duration sort, not an independent BM25 relevance-order oracle.
- Repeated identical `(family, fixture label, offset, limit)` cases must preserve ordered-row bytes and Top50. At default n, most distinct reference labels run only once; the primer/reference-00 pair repeats. There is **no baseline-loading/comparison CLI**, so this does not prove historical/new-version ranking equivalence by itself.
- Paging freezes the full snapshot row hash, sweeps every row without omission/duplication, then tests boundary/empty pages. `_filters`, `_semantic` and `organization.record_search` are replaced by failures during paging/rejection (`:505`); identity checks and metadata hydration remain active and timed. Conflicting page inputs reject with the pagination error; expired/missing page/refinement tokens reject with the snapshot error instead of widening scope.
- Row hashes cover ID and three numeric score columns, **not** member signatures, executed options, parent binding or tree metadata. Current service identity capture/page validation is exercised on an unchanged catalog, but there are no deliberate ID-rebind, revision-change, corrupt-schema or invalidation experiments here.

Warm median/p95 excludes primers; p95 is linearly interpolated (`:539`). Timings include guards, service identity work, hydration and history enqueue/receipt work, not fixture derivation, vector proof or post-call assertions. The history projector can overlap later calls after the guard fix. No process/OS/model-cold claim is supported: reference proof already reads vector pages, and prior families warm service state. `passed=true` has **no latency-budget threshold**; slow-but-correct runs can pass. Read exit status together with `passed`, `warmCoverageComplete`, every sample assertion, unchanged-input flags, guard counters and the newly required history-drain evidence. Argument/layout failures occur before the report-producing try/finally and may produce no JSON.

## Boundaries and remaining risks

- **Owner scheduling is out of scope.** The harness calls `DesktopService.search()` directly (`:358`), bypassing worker envelopes, native IPC and `RequestScheduler`. Actual owner tags enter through `desktop_worker.py:95`; `(scope, owner)` admission/cancellation lives in `request_scheduler.py`. With no request context, `checkpoint()`/`commit()` are no-ops (`request_context.py:66`). Do not pass an invented `owner` search kwarg or claim queue fairness, cross-owner cancellation, commit receipts, backpressure, responsiveness or concurrency from this report.
- **Persistent SearchTree acceptance is absent.** No save/load/restart/restore or `within_tree_node_id` request is exercised. Live snapshot limits remain 8 sessions, 2,000,000 aggregate rows and 900-second TTL (`search_sessions.py:30`). Immediate parent/child use and token-only paging fit the intended sequence; extra intervening searches, heavy stalls or another user of the same service could expire/evict tokens. Do not raise production capacities or remove expiry assertions to make the harness pass.
- **New retrieval features are not covered.** No explicit retrieval policy, non-neutral personalization, text embedding, Chinese translation, external/audio upload, favorites/tags/playlists, model quality or GUI latency matrix. Reference searches use already-owned vectors only. Missing inference coverage is intentional; fallback model/source access remains fatal, even if the service catches the original exception and returns a warning.
- **Isolation is an operational prerequisite, not proven by these guards.** Original D:/Z: file opens and known source-audio suffixes are blocked; vector memmaps must use `mode="r"` and permitted owned artifacts. Size/mtime/device/inode checks detect drift, not whole-matrix cryptographic equality. Python audit hooks do not comprehensively police native SQLite WAL/SHM/temp I/O, deletions or third-party native code. Keep exact-target/redirect checks, E: temp paths, no competing QA writer/active render/index job, and normal sandbox restrictions. Do not weaken a guard in response to an unexpected native/model access.

## Audit fingerprints

Small source hashes only; no database or matrix hashing was performed. These identify the inspected code, not a frozen future parent build.

| File | SHA-256 |
|---|---|
| `scripts/benchmark_search_scopes.py` | `27e0a9b9610609ba073342b0ac312f59f820274086b31b2109bb912d9a36ba77` |
| `src/sfx_model_kit/desktop_service.py` | `6c84ed6ef02bb1bc6183db5c164a096c5f5d49bf2cec4d1ebdd14d2b3985f0ea` |
| `src/sfx_model_kit/desktop_schema.sql` | `355d2e52e746c0f18e2ca9169e94f4bc3a999c97383ca6c4497e74be0ca457d5` |
| `src/sfx_model_kit/search_identity.py` | `3076cee3b725b04f4cf60fdfb2a54628b8d8354549db5038970f324c78f92a87` |
| `src/sfx_model_kit/search_tree.py` | `eab3b64eafe4bb4f9332ec766cb99aa3e97647fe1fc533d60d6313e0f199ad81` |
| `src/sfx_model_kit/search_history.py` | `b92560e4042a5f05b01ba6cb4960b5571bf28185587e9d93107ac555312b4430` |

**Handoff:** correct the narrow harness integration/proof gaps first, preserve all existing membership/ranking/fail-closed assertions, then let the parent schedule the guarded sequential run. Keep owner/concurrency, persistent-tree, cold/new-text/quality and full R0–R9 acceptance evidence separate.

## Addendum — authorized harness corrections, frozen 2026-09-09

The parent subsequently authorized changes only to this harness, a new guard test file and this addendum under the existing master plan. **The proposed integration fixes are now implemented and unit-verified; no live-QA benchmark was run.** The original audit above records the pre-change state. Its unchanged-harness blockers and old fingerprints must not be mistaken for this new freeze. R0–R9, all 57 acceptance rows, the master plan and production/test files owned by the parent remain outside this sidecar's write scope.

### Implemented boundaries

- `scripts/benchmark_search_scopes.py:99`: exact QA primary/history raw paths and canonical `?mode=ro`/`?mode=rw` URIs only; URI forms require `uri=True`. Exact `:memory:` is a separate non-disk case. Every guarded connection retains ATTACH/DETACH denial. Both allowed databases and each `-wal`, `-shm`, `-journal` sibling are resolved at guard entry and before disk connects; redirected, non-regular and multiply hardlinked artifacts fail closed. Other QA databases, tree storage, source/personal databases, relative paths, alternate/extra URI parameters and disk sidecars as connection targets remain rejected. This adds no OS permissions and does not claim a race-proof native-I/O sandbox.
- `:155`: active index jobs and existing active render jobs are rejected in preflight and rechecked immediately before service construction. An absent render table is permitted; no job state is changed by these checks. Exclusive QA ownership is still the parent's operational gate.
- `:172`: preflight now requires the real trusted schema6 contract before initialization, rather than silently accepting an older/untrusted catalog. Migration rows and identity objects/revision are exposed as `catalogSchema6`; identity-bearing file fields and streaming FTS-content hashes participate in unchanged-input evidence. The source manifest now includes the seven previously omitted direct identity/tree/history/context/policy/status helpers.
- `:206`, `:222`: the no-history proof hashes complete logical primary history plus journal events, high-water metadata, schema/application ID/version—not unstable physical WAL bytes. Five-second bounded history drains run after initialization, before and after the scope/paging phase, and at close, outside timed `search()` calls. Every returned reference receipt must be durably committed; batches of at most 128 prevent the 256-terminal-receipt retention limit from losing proofs when `--samples` is large. Reference search enqueue/projector behavior is real and unchanged, not stubbed to obtain a pass.
- **Flush/close correction to the original recommendation:** the inspected `SearchHistory._wait()` currently returns `projectorStopped` through both APIs, but the harness does **not** require it (or closed admission) from `flush()`. Flush acceptance checks known/drained counts, zero pending/failed/deferred/in-flight, clean status and matching committed receipts. Only `close()` additionally requires `projectorStopped=true` and `admissionClosed=true`. Failed cleanup cannot produce a passing report.

Existing membership, ranking, repeat-hash, beyond-visible-parent, paging sweep, fail-closed expiry and model/source guards remain intact. The seven families and search-call sample formula are unchanged; extra drain/status/receipt operations are unmeasured administrative work. New report evidence includes `historyDrains`, per-reference `historyReceipt`, and the full before/after scope-history hashes. These guarded timings are still not directly interchangeable with an unguarded profiler or the old synchronous-history harness.

### Red/green evidence

- Pre-change focused red: **3 failed** in 19.07s for the real history-journal allowlist failure, journal high-water omitted from the hash, and missing source-manifest helpers; another **3 failed** in 26.18s for missing identity/FTS input evidence and failure to reject untrusted migration/trigger state. Initial scaffold failures for absent new helpers were not used as a claim of reproduced production behavior.
- Final frozen suite: **68 passed in 30.95s**, exit 0, only `tests/test_scope_benchmark_guards.py`. Coverage includes raw/ro/rw/memory/URI allow-deny behavior, ATTACH/DETACH, all database/sidecar suffixes, connection-time redirect rechecks, actual E: hardlinks, active-job non-mutation, flush/close invariants, committed receipts, real async SearchHistory with a held primary writer, full journal hashes, and trusted schema6 evidence. Redirect resolution is injected in unit tests; this does not claim an actual Windows junction/hostile race test. No GUI/model inference or original data was involved.
- Test invocation: existing venv Python with `-B -s -m pytest -p no:cacheprovider --basetemp <fresh E: temporary directory> tests/test_scope_benchmark_guards.py -q --tb=short`; process-local `TEMP`/`TMP`/`TMPDIR` were the existing workspace `.tmp`, `PYTHONPATH` was workspace `src`, and plugin autoload was disabled. Final synthetic root: `E:\zhaoshangqi\AI\soundseeker-model-kit\.tmp\scope-guards-frozen-54612a4892be4fd395628aad3b6bc70b`. No cache deletion/reuse, installation, escalation or live-QA connection was needed.

### Frozen source hashes and handoff

| Changed executable/test file | SHA-256 |
|---|---|
| `scripts/benchmark_search_scopes.py` | `326151bdaca27d1eb5587bf6c75c04572bbceb39d66c4f6de9a1f5ff5a1d48f3` |
| `tests/test_scope_benchmark_guards.py` | `cc97b6d51f93c8db4cf8fc4504908f4f134f9a3e4f63523271d49dbdb0c5d9ef` |

The third authored file is this audit addendum. The parent changed `desktop_service.py` during this work (last observed SHA-256 `fcfdb2de8567380e8ef4434a4e0c7288e17c36437cf0057bcf3b0ccdb8f45b8a`); that drift was preserved, not overwritten or folded into a claim of frozen production acceptance. `SearchHistory`, `search_identity.py` and `search_tree.py` still matched the original audit's hashes at final inspection.

**Parent handoff:** after production sources settle and the QA root is exclusively idle, use the exact PowerShell benchmark command in the CLI section above; its arguments/path remain supported. Inspect exit status, `passed`, complete warm coverage, unchanged-input checks, all sample assertions and all history-drain/receipt evidence. A new live-QA report, owner/concurrency matrix, persistent-tree acceptance and full-goal acceptance are still pending—not implied by these 68 unit tests.

## Addendum — parent import-lifetime correction review, 2026-09-09

**No blocking correctness issue found in this bounded delta.** Read-only inspection of `reports/search-scopes-2026-09-08-205932-205158-48312.json` confirms zero samples and `passed=false`: the schema6 preflight's first package import reached `__init__ -> index -> runtime -> onnxruntime -> platform.win32_ver -> subprocess`, which the still-active audit correctly rejected. Its before/after harness hash is the preceding `326151bd…` freeze. The earlier unit green did not establish fresh-process import safety.

The parent's `platform_import_guard()` (`scripts/benchmark_search_scopes.py:364`) now starts before the preflight identity import (`:173`) and covers NumPy/service/runtime imports in `safety_guards()` (`:373`). Synchronous transitive package imports therefore run inside the same context. The replacement uses actual `sys.getwindowsversion().platform_version` values, requires Windows, and restores the original probe on normal or exceptional exit; it does not disable the subprocess audit at `:698` or extend database/model permissions. Its scope ends after imports, not around benchmark execution.

The new test (`tests/test_scope_benchmark_guards.py:32`) intercepts the identity import, makes the unguarded platform probe fatal, checks the exact local version tuple, and verifies restoration after the injected exception. This tests import-boundary placement without relying on a warm module cache; it is not itself a complete fresh-process import run. Parent-reported evidence is the new test red **1** then green **1**, plus the earlier **68 guard + 12 page = 80 passed in 37.69s**; neither was rerun here, and these separate versions/runs are not claimed as a new 81-test full pass. The replacement real benchmark remains the parent's evidence to collect.

| Reviewed file | SHA-256 |
|---|---|
| `scripts/benchmark_search_scopes.py` | `aef3ecc159e544b8e713b2c9131a5c66469271313f02213cd689d8c5d708a701` |
| `tests/test_scope_benchmark_guards.py` | `9685c68415cf502b0fee185e380294254427719df5f1fee24c1d5222f64636cc` |

An in-memory inverse-delta check reproduced the prior full script/test hashes (`326151bd…` / `cc97b6d5…`), confirming that these files differ from that freeze only by the reviewed import-guard extraction/placement and new test/imports. No reconstructed file was written or executed. This follow-up writes only this addendum: **no tests, benchmark, profiling or production edits**, and no inspection/interference with the running replacement benchmark. The parent's authorization wording under the existing master plan is preserved; the full goal and R0–R9/57 acceptance scope remain active/unchanged.

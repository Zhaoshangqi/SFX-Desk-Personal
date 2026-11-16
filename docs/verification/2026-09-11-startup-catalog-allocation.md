# Startup catalog eligibility allocation: bounded backend improvement

## Scope and outcome

Product change: `src/sfx_model_kit/primary_eligibility_cache.py` only. New regression tests: `tests/test_primary_eligibility_allocation.py`.

The demonstrated improvement is a smaller first catalog request when a valid eligibility sidecar already exists. It does **not** resolve the approximately 3.25-second first request without that sidecar. No frontend, `DesktopService`, preview/audio, request scheduler, launcher, packaging, dependencies, or production data were edited by this task. The parent's draft-preserving `App.tsx` startup change is untouched. No Git operations: this workspace is not a repository.

Bounded ancestor and scoped `AGENTS.md` checks found no additional files; the supplied global instructions apply.

## Isolation and measurement conditions

- Input was the existing backup `.cache/startup-catalog-20260911-f4707442d0e8`, **not** `personal-data/default` or the original application/index.
- SQLite's backup API read `app.sqlite3`, `search-tree.sqlite3`, and `search-history.sqlite3` through `mode=ro` connections into the new, task-owned directory `.cache/startup-backend-20260911-763cd95c0860`. No source rescanning or importing occurred.
- The isolated catalog contains 157,774 files and two libraries: Boom Library 157,738; Air 36.
- Python 3.11.9, SQLite 3.45.1, Windows build 19045; `.venv/Scripts/python.exe`, with `scripts/dev-env.ps1` applied. Test temporary files, bytecode, reports, and derived cache files stay under the E-drive project.
- Each sample is a **fresh Python process and fresh `DesktopService`**, sequentially run on the same isolated catalog. No model loading, index jobs, search warmup, app window, or audio work. Assertions check runtime, translator, model hashes, and indexer thread remain absent.
- Every sample uses the same first request: blank query, `mode="hybrid"`, `sort="relevance"`, `limit=200`, `filters={"libraryIds":["ss-eb4a918ffa12428f095f"]}`. Expected total: 141,858.
- Health and a read-only `PRAGMA quick_check` precede each search. OS caches are **not flushed**; quick-check warms catalog pages. "Cold" here means no eligibility sidecar and no in-process cache, **not cold physical disk**. "Warm" means a valid persisted sidecar but still no in-process caches.
- First-search wall time excludes module import, construction, health, quick-check, and later page checks. This is backend request time, **not first UI frame latency**. Background system load is not controlled.
- Before/after attribution uses three alternating-order pairs per cache condition. The baseline module was saved before the patch, then loaded under a separate package-qualified name and substituted only into the benchmark process. No shared product file was reverted. The only first-search implementation variable is this eligibility allocation change.

## Root cause and chosen fix

The initial cold cProfile run measured 5,231 ms for the first search: eligibility 4,002 ms, identity capture 839 ms, snapshot assembly 91 ms, and result-page assembly 5 ms. Eligibility read and parsed all 157,738 scoped metadata records before determining the complete eligible set. JSON parsing remains necessary under the current exact semantics; identity capture also remains necessary for complete snapshot membership.

A fresh process with a valid sidecar avoids metadata parsing, but its profile still showed eligibility taking 1,201 ms (profiling overhead included). Loading each flag constructed a temporary `_Entry` just to measure it, summed the same fixed object sizes, discarded that entry, then constructed the retained entry. Cold metadata admission did the same repeated work. For this scope that is 157,738 throwaway entry allocations. Sizing-related `sum` calls contributed to the observed hot path; the profiled whole search made 1,088,293 `sys.getsizeof` calls.

The patch computes the fixed overhead once per module import using the **current runtime's** object sizes. Each row still measures its own integer ID size; the 16-byte revision, boolean, charge integer accounting, and slotted-entry overhead remain exactly as before. The same expression is used for capacity reservation, disk hydration, and metadata admission. No cache format, schema, primary-selection rule, admission limit, revision validation, publication ownership, cancellation point, or identity signature is changed.

This deliberately avoids shortcuts such as regex extraction of `is_primary`, skipping per-file revisions, page-only identity capture, or releasing an incomplete snapshot. Those could alter duplicate-key/malformed JSON behavior or weaken restore validation.

## Before/after measurements

Unprofiled first-search wall time, milliseconds; each column contains three fresh processes in paired order:

| Eligibility sidecar | Baseline samples | Patched samples | Baseline median | Patched median |
| --- | --- | --- | --- | --- |
| Absent | 3169.1, 3247.6, 3632.8 | 3247.1, 3057.0, 3416.6 | 3247.6 | 3247.1 |
| Present and validated | 1206.7, 1193.7, 1194.6 | 1069.9, 1081.4, 1059.7 | 1194.6 | 1069.9 |

The validated-sidecar first-request median improves by **124.7 ms (10.4%)**. Its eligibility component improves from **515.2 to 374.5 ms (27.3%)**. All three patched warm-sidecar samples are below all three paired baseline samples. This is a modest, repeatable improvement, not an instantaneous catalog or a model/search-mode speedup.

The no-sidecar medians are effectively identical. Its eligibility medians are 2521.1 versus 2527.5 ms; variation from metadata reads/parsing and disk publication dominates this small allocation saving. **No cold-cache wall-time improvement is claimed.** Earlier non-paired baseline samples ranged from 3552.6 to 4158.0 ms; comparing those directly to the later patched samples would overstate the effect.

Diagnostic profiles also show the removed work: fresh warm-sidecar eligibility 1201.3 to 766.6 ms with cProfile, whole-search `sys.getsizeof` calls 1,088,293 to 457,341, and `sum` calls 157,741 to 3. These profiled durations are not the unprofiled performance claim. Identity work remains approximately 0.45 seconds unprofiled for the first complete scoped snapshot.

## Correctness and regression evidence

- TDD red: the two allocation tests fail before the patch, observing **16 allocations for eight retained flags**, for both uncached metadata and persisted flags. The two accounting-equivalence cases already pass and serve as behavioral controls. Log: `red.log`.
- Green: **122 passed in 20.99 seconds**, covering the new tests plus primary eligibility caching and persistence. Log: `green.log`.
- New accounting tests compare the retained charge to the original calculation across small IDs, 30-bit boundaries, 60-bit IDs, and SQLite's maximum positive 64-bit ID, for both cold and persisted flags. Both eligible and ineligible flags are covered.
- Across **22 measured fresh processes**, the same query, totals, library counts, full rank-row hash, full member-signature hash, and pages at offsets 0, 200, and 141,658 match. The repeated same-service request also has byte-identical complete rank rows and signatures.
- Complete 141,858-row snapshot SHA-256: `9b19c22ae3818f8a9f752f307dd24780fff18c39c89bc91500bdbb2e92d94967`.
- Complete member-signature SHA-256: `29f4978105a776c345b9bba9c9ff0802acc9646f3a23a9e73e827f655af075f6`.
- Additional isolated full-catalog check: all libraries return 141,894 eligible rows (200 on the page); explicit `libraryIds=[]` returns zero, and an unknown library raises an error instead of broadening scope. Paging the earlier all-library snapshot after those requests preserves its complete rows and signatures. Evidence: `catalog-boundaries.json`.
- Targeted safety regression: **47 passed in 20.34 seconds**. This covers all identity-cache, snapshot-construction, and snapshot-publication tests plus explicit workspace empty-group/paging preservation, deleted-member restore rejection without partial publication, off-page ID rebinding, corrupt tree sidecar rejection, secondary-flag changes versus frozen saved trees, and Unicode/duration ordering. Log: `safety.log`.
- Completed validation total: **169 tests** across the two non-overlapping passing runs. An optional 25-file broader sweep was interrupted for the requested bounded handoff; `regression.log` is incomplete and is **not** counted as a full-suite pass. No new feature work or additional product changes were added while waiting.

## Reproduction and artifacts

All task artifacts below are under `.cache/startup-backend-20260911-763cd95c0860/`:

- `measure.py`: guarded, isolated fresh-service benchmark; refuses report overwrites. `--cold` removes only the exact task-owned derived eligibility `.bin`, never source or catalog databases.
- `baseline_primary_eligibility_cache.py`: pre-patch module, SHA-256 `6cd397b02e78cfcf63c7886386a425139f236dcd364f0ce1e72959c3543e852d`.
- Patched module SHA-256 at measurement: `96641b5f2dbc7663713225cd8e7d1fb14643b2564cd324bdafaa107c3871d82e`.
- `before-profile.*`, `before-warm-profile.*`, `after-cold-profile.*`, `after-warm-profile.*`: diagnostic JSON and raw `.prof` files.
- `baseline-paired-{cold,warm}-{1,2,3}.json`, `after-paired-{cold,warm}-{1,2,3}.json`: claim-bearing unprofiled pairs.
- `before-{cold,warm}-{1,2,3}.json`: earlier baseline samples retained, not substituted for paired comparisons.
- `red.log`, `green.log`, `safety.log`: completed TDD and targeted safety evidence. `regression.log`: interrupted optional wider sweep, not acceptance evidence.

Run from the project root, choosing new labels for every invocation:

```powershell
. .\scripts\dev-env.ps1
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe .cache/startup-backend-20260911-763cd95c0860/measure.py check-baseline-cold --baseline --cold
.\.venv\Scripts\python.exe .cache/startup-backend-20260911-763cd95c0860/measure.py check-baseline-warm --baseline
.\.venv\Scripts\python.exe .cache/startup-backend-20260911-763cd95c0860/measure.py check-after-cold --cold
.\.venv\Scripts\python.exe .cache/startup-backend-20260911-763cd95c0860/measure.py check-after-warm
```

## Remaining concern and minimal next step

The main no-sidecar cost remains full-scope metadata eligibility decoding; first-session complete identity capture also remains. Existing cache reuse is much larger than this patch's gain. The minimal next investigation is to measure, read-only, whether the intended launch repeatedly finds a missing or rejected eligibility sidecar and record the binding/revision reason. Do not loosen validation or use the old 3316 ms hybrid versus 274 ms subsequent keyword samples as a mode comparison.

If absent-cache first-display latency still needs a substantial reduction, a separately designed, transactionally versioned eligibility projection built by existing catalog writers would need migration, arbitrary JSON equivalence, rollback/concurrent-reader, and cache-corruption tests. That is outside this bounded change; no such rewrite is implemented here.

Native first-frame timing, the player's 300 ms delay and high-quality region audition, waveform/FFmpeg preview, Rust handshake, packaging, and release acceptance remain with the parent. This task does not claim those were verified.

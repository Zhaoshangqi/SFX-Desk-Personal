# Bow query fidelity

## Investigate (completed)
- Reproduce Chinese bow versus English prepared-query results in an isolated existing E-drive catalog.
- Verify original executable hash and the pre-translation domain-term table/call order read-only. Do not modify or run the original app or production profile.
- Separate wrong top ranks from the already-explicit all/auto/manual candidate policy. Do not silently change saved scopes or filter defaults.

Evidence: the pinned executable's ordered pre-translation table maps 弓箭 to `bow and arrow shoot`. On the same 141,638-candidate isolated catalog, changing only this input reproduces all 16 screenshot positions and rounded scores. `Archers` reproduces the incorrect crowd results.

## Repair (completed)
- Add failing regressions for domain-term preprocessing, mixed text, English preservation and translator laziness.
- Restore the missing general preprocessing step, not a filename boost or query-specific ranking override.
- Keep embeddings, index rows, fusion weights, personalization and durable snapshots unchanged.

Source verification: 130 targeted tests passed. After the fix, Chinese 弓箭 returns exactly the prepared-English top 50, and all other before/after control top 50 rows and scores remain identical. Pure domain terms bypass translation-model initialization.

## Verify and deliver (completed)
- Compare the screenshot's leading bow rows and displayed scores, plus existing spider/armor/FPS controls, before/after.
- Run affected tests, rebuild the actual worker, validate the packaged request path against the isolated catalog, then switch the launcher to a fresh candidate.
- Keep count/near-tie/personalization limitations explicit; no claim of identical 699 total without verified native admission semantics.

Completed: 520 backend tests passed; front-end and Rust release builds passed; new frozen-worker package verified screenshot top 16 and five control/repeat searches on the isolated catalog. Ordered packaged terms equal the pinned source table. Root launcher now targets bow-query-20260910-v1 and its app/worker hashes match the successful report. Existing production binding and old package are preserved. Read-only independent review found no P1/P2 blockers. Native UI/playback/DAW smoke testing was not repeated because no changes were made there. Native 699-count admission parity remains explicitly out of scope for this repair.

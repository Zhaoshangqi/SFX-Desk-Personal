# Fast search v19 verification

## Scope and behavior

An explicit `快速搜索（近似）` strategy uses up to 4096 ANN candidates and up to 2000 keyword candidates, with original CLAP scoring for the keyword additions. Candidate fusion retains the existing formula. Results use an absolute 0.20 semantic floor and a 2000-result cap, not a falsely global distribution computed from selected neighbors. Complete focused search remains available and remains the default. Existing search history retains its recorded policy.

Approximation and fallback notices are always visible above results, not hidden in diagnostics. Candidate counts are not full-library totals. Approximation persists through pagination, history and keyword refinement. Unavailable, invalid or empty ANN results fall back to complete focused search; small scopes use complete search directly. Cancellation propagates rather than becoming fallback.

Result-page SQL no longer fetches unused metadata blobs. Fast keyword retrieval uses FTS5 rank with the same BM25 weights and row IDs instead of fetching stored IDs and sorting the auxiliary function. Complete keyword retrieval remains unchanged. SQLite documents this LIMIT-oriented optimization at https://www.sqlite.org/fts5.html#sorting_by_auxiliary_function_results.

## Automated checks

- `.cache/v19-policy.log`: 179 policy, accelerated-policy and candidate tests passed.
- `.cache/v19-service-green.log`: 23 service and integration tests passed.
- `.cache/v19-io-green.log`: 29 candidate, service and text-index tests passed after correcting a misplaced test continuation. Projection parity and FTS score parity are covered.
- `.cache/v19-ui.log`: 32 passed, two timed out at the existing five-second limit. Both pass in isolation in `.cache/v19-ui-retry.log`; no timeout increase. This is not an assertion that the combined suite was fully green.
- `.cache/v19-ui-build.log`: TypeScript and Vite build passed.

## Isolated real-catalog measurements

Report `.cache/fast-search-16eb1e5d/report.json`: 222515 eligible candidates, twenty Chinese queries, ready ANN/model state, fresh per-run translation and embedding caches. Source service only, no native UI/IPC timing, OS cache not flushed. Preparation took 6.39 seconds and is excluded from query times. A preceding run that prepared the index took 62.36 seconds; first preparation is not instantaneous.

Fast queries ranged from 368 to 1706 ms; 16/20 were below one second. Remaining translation, encoding and startup costs prevent a guarantee that every arbitrary query is subsecond. The earlier pre-projection/rank run took 919–3185 ms; it also overlapped UI tests, so this is not a controlled attribution of the entire improvement to these two edits.

Against complete focused search on the same catalog, nineteen queries had identical top-20 membership; magic impact matched 18/20. Top-100 overlap ranged from 78% to 100%. These are sample membership comparisons, not ordering parity or a general recall guarantee. Full comparison queries reuse the preceding fast query's translation/embedding caches, so their end-to-end times are not an equal-cache speed comparison.

No production catalog, source audio, user model, scanner state or running application was changed by these measurements. Package gates and promotion evidence must be recorded separately before release is claimed.

## Package gates and promotion

Candidate: `portable-candidates/fast-search-20260923-v19/SFX Desk Personal`.

- `.cache/v19-package-parity.log`: all 24 checked backend modules match source.
- `.cache/progressive-package-qa-6e974f614e/report.json`: passed; packaged native ANN on 10000 synthetic rows, full/progressive first-page parity, fast approximate metadata and candidate path, clean exit. Synthetic scores fall below the fast threshold so this gate has zero retained fast results; nonempty result behavior is covered by service tests and the real-catalog benchmark.
- `.cache/gpu-worker-qa-323977ebfc/report.json`: passed; actual CUDA audio provider, two valid files indexed and a corrupt file skipped, clean exit.
- `.cache/v19-native-build.log`: release build passed; linker emitted its import-library creation message as one warning.
- Desktop SHA256: `5580F3EBCB16A568C694B843382D798DAE73CD77ACB5919A0514CE9B12447A25`.
- Worker SHA256: `E5AEB68F5289E66F206BADA54DAEE6654EE3A979E4E3544A73F3BA686B3F6719`.
- `.cache/v19-release/manifest.json` records packaged file hashes; previous launchers are backed up alongside it. Both project launchers now target v19. The data-location sidecar remains unchanged.

Normal restart through the project launcher is required to use v19. No user process was restarted. Select `快速搜索（近似）` explicitly; the complete focused default and existing history strategies have not been silently replaced. Automated gates do not constitute native UI or audition acceptance.

# Empty history must not hide the catalog

## Root cause and fix

- `desktop/src/App.tsx` cleared the active results after deletion but only restored a replacement when the backend returned another active search node. Deleting the last node had no catalog fallback.
- The restore-in-flight path cancelled its request before evaluating request ownership, and could also leave a blank view. Capture ownership before cancellation and handle removal of the pending last restore.
- Reuse workspace-scoped `homeColumn()` for the focused view. Reset obsolete query/filters and browse by name; do not immediately save a replacement history node. An empty workspace remains `libraryIds: []`, not an all-library search.
- Preserve newer query/draft ownership and existing surviving-node restoration. Clear deleted-node cursors from pinned duplicate columns without filling unrelated columns.
- Keep initial browse eligible while the library list is empty, so the first later library publication can load results. Existing catalog browsing on empty-history startup remains supported.

## Regression evidence

- `.cache/empty-history-red.log`: four new cases fail before fixes (last deletion and first library after empty startup).
- `.cache/empty-history-red-scope.log`: all-library, selected-library and explicitly empty workspace deletion cases each fail before fixes; arrays passed as named test cases to preserve empty-array semantics.
- `.cache/empty-history-restore-red.log`: pending last restore deletion fails before the cancellation-order fix.
- `.cache/empty-history-focused.log`: initial focused run, 68 passed.
- `.cache/empty-history-full-final.log`: 65 files / 1234 tests passed, 111.80 seconds. Typecheck also exited 0.
- The old duplicate-column test expected every view to stay empty after last deletion. Updated it to require only the focused view to show a distinct catalog result, with pinned duplicates cleared and no replacement history persisted.
- Native harness safety self-tests: 37 passed. JSDOM media-method notices are not listening evidence.

## Native desktop verification

Only the existing three-audio synthetic profile under `.cache/library-progress-packaged-20260910T054342Z-de6b49c4a615/data` was used. The opt-in `--empty-history` mode validates the source fixture, checks runtime data/model identity, deletes fixture search roots through the UI, verifies an empty history alongside all three catalog rows, and reloads from that empty history. It skips indexing tests. No real profile, original installation or real index is opened by this test.

- Old `library-workspaces-20260910-v3`: reproduced the bug. Final deletion acknowledged, zero history and blank catalog, no subsequent browse RPC; expected timeout waiting for browse. Evidence: `library-progress-ui-bc2b3c03dae94db6b0506f15aa793b61/report.json` and `failure.png` within the QA profile.
- New `empty-history-20260910-v1`: passed. Evidence: `library-progress-ui-009e233e5e4846308e0f693e3f0feca8/report.json`, `empty-history-catalog.png`, and `empty-history-reloaded.png` within the QA profile.
- Native fallback: `{query: "", mode: "keyword", sort: "name", filters: {}, limit: 200, offset: 0}`. All three files visible while durable history is empty; all three visible again on reload.
- Both runs: source hashes unchanged, owned processes cleaned up with exit 0, no remaining owned PIDs. New screenshot visually inspected. Workspace and delayed-request edge cases are covered by frontend tests, not a new full native workspace regression in this turn.

## Delivery

- Candidate: `portable-candidates/empty-history-20260910-v1/SFX Desk Personal`.
- App SHA256: `0f722aba814ead1f7aef22f07f91b2581014bdf082eb4cd37a528bb0b10e232e`.
- Unchanged worker SHA256: `77ddcf56415f8893e7cc40b7c43cb8028c7b37b59c1614cecf4aca7519b363be`.
- `.cache/empty-history-build-final.log`: typecheck, Vite and offline release build passed. Existing linker informational warning only. Worker reused with `-SkipWorker`.
- `data-location.json` continues pointing to `E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`.
- Root `Start-SFX-Desk.cmd` points to the verified new candidate. No installation or dependency changes; output/cache writes remain on E. User closes the old window and relaunches; no reimport required.

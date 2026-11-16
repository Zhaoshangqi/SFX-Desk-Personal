# Library usability hotfix implementation plan

Approved by the user's latest request to prioritize import speed/persistence, compact history and Chinese UCS. This supersedes the previous performance experiment as the active increment; full57/R2-R9 remain open. No Git, installations, desktop/browser/DAW control, original-index writes or source audio edits. All tools, tests, copies and packaging stay on E. Preserve the running/old package and user library; never silently create an empty replacement for a configured missing profile.

## Design

- Library persistence: keep a stable explicitly configured data directory across candidate updates. Native startup reads an optional strict version1 `data-location.json` beside the executable, with an absolute non-C dataRoot; explicit environment override retains precedence. A configured profile must already contain app.sqlite3 or startup fails clearly. Fresh portable packages without config retain their current default. Builder supports passing this config, without moving/deleting data. Delivery uses a verified owned copy or a pre-upgrade backup and does not silently take over a running profile.
- Import: show imported state independently of original SoundSeeker readiness. Unchanged source/owned-generation contents can reuse the completed imported generation after integrity checks, without another directory copy/SQL rebuild. For first/changed imports batch metadata/FTS materialization while retaining source consistency, exact model/vector mapping and one atomic activation. No CLAP inference or rescanning source audio. Unknown overlap, changed source or corrupt copies must not be called a successful reuse.
- History: default collapsed compact toggle; expand into a bounded overlay/panel instead of consuming result-list height as nodes accumulate. Keep complete saved search tree and errors/retry/delete actions; do not discard history to hide the symptom. Keyboard/Escape and close must work.
- UCS: load the existing753-entry bilingual JSON dictionary without initializing models. Add optional categoryZh/subcategoryZh to facet rows, preserve English fields and CatID/count/filter semantics. UI defaults to Simplified Chinese with English switch; category search matches both languages/CatID. Unknown translations fall back visibly to existing names. Persist language locally, not in source indexes.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Freeze focused contract and boundaries | completed | Prior live diagnosis:0445 package owns157738 files/157518 active vectors, separate old data roots; full-copy import and expanding history found; bilingual dictionary already bundled |
| Implement import, profile and interface fixes | completed | Backend17 targeted tests; profile copy5 tests and verified closed-profile copy; frontend839 tests/typecheck; native/schema worker184 Python and22 Rust tests |
| Verify exactness, reuse and layout behavior | completed | Review findings fixed;28 final targeted tests,209 native tests; full157738/157518 exact projection/vector order and FTS checks; first39.19s/reuse3.82s single measurements; no GUI claim |
| Deliver guarded side-by-side candidate | completed | New1045 App+Worker built; fixed profile/launcher and usage docs; actual frozen Worker reuse and broader real-model/clip/tree QA pass, source old App/mainDB hashes unchanged; native GUI/DAW acceptance explicitly deferred to user |

## Ownership

- Parent: desktop_store.py import/put_details only (not initialize), desktop_service.py import/facets only, new pure label/import helpers, backend/import performance tests and docs/evidence/delivery profile copy.
- Frontend worker: desktop/src/App.tsx, LibraryNavigator.tsx, contracts.ts, SearchTree/history wrapper, relevant CSS/tests. Backend supplies facet categoryZh/subcategoryZh and `health.importedLibraries` optional array with sourceLibraryId/libraryId/files/vectors. Import response adds reused:boolean. Current SoundSeekerStatus source IDs remain unchanged.
- Native/schema worker: desktop_store.py initialization only, bundled canonical initial-schema SQL and parity/invalid-schema tests required to close pre-existing KP-02 before packaging; portable.rs/state.rs and tests for strict data-location.json; build-personal.ps1 optional DataRoot argument (no actual build). Does not change parent import/facets/frontend files.

Previous uncompleted experimental benchmark proof helpers/tests KB-01/KB-02 remain deferred; do not present their currently red tests or an interrupted broad run as green. Previously fixed cache KP-01/KP-03 remain intact. The schema worker closes the production KP-02 prerequisite only; do not resume unrelated feature/performance expansion.

# Result columns implementation increment

Parent: `2026-09-08-full-fidelity.md`; R2 remains active, R0–R9 and all 57 acceptance rows remain in scope. This increment covers the independent result-column navigation shared by R2/R5. It does not claim complete original parity, GUI validation, or DAW drag acceptance.

## Contract

- Keep one global catalog, search tree, and bottom audio player. Each runtime column owns its query draft, results, paging, selection, scroll position, loading/error state, and search request lifetime.
- Focusing another column must not infer again or cancel the previous column's request. A late response belongs only to its originating column; closed/replaced/API-obsolete columns reject it.
- Opening a tree node into a column does not create another tree node. Explicit node opens add columns when enabled; only a truthy matching origin seed plus kind may reuse an unpinned column.
- Pin protects against close/reuse. Closing a column never deletes search nodes or source audio. Closing main with another column transfers the first donor view into stable main without querying or unioning results; closing the last unpinned column blanks it.
- Preserve strict durable parent scopes and fail-closed paging. Background completions cannot steal the focused tree cursor. Node deletion cleans every affected runtime reference; do not reproduce dangling-reference defects.
- Runtime column layouts are not given speculative full restart persistence. Existing durable search nodes remain authoritative across restarts.
- Exact width, collapse, and breadcrumb details follow the bounded original-source audit; unknown behavior is labelled, not invented as original fact.
- No desktop/browser/DAW control, no original installation/index/audio writes, no auth changes, no installs. All files and build outputs stay on E:. The 0145 preview remains untouched.

## Steps

| Step | Status | Evidence |
|---|---|---|
| Audit and freeze column contracts | completed | `../../verification/2026-09-09-result-columns-original-audit.md`; executable/manifest and all 26 resource hashes match |
| Test isolated column state ownership | completed | Generic store 57 tests passed before integration-review extension; initial App red then independent draft/page/close tests green |
| Integrate real panes and tree navigation | completed | Real weighted panes, column navigation, seeded audio/reference lanes, breadcrumbs and independent player owner integrated; focused-query render isolation red/green |
| Review and validate regressions | completed | Frontend797/41, Python232 and final full native suite pass; independent owner/player review has no remaining confirmed P1/P2. Strict owner-version handshake additionally red/green and independently rechecked |
| Package and record remaining gates | completed | Fresh `result-columns-owned-20260909-0400` App/Worker built and actual owner/model/clip/tree checks pass; source250/package297 manifests and acceptance JSON recorded, README updated. The flawed 0325 package remains unpromoted; master R2 and all manual gates remain open |

### Review-driven protocol dependency

Add optional bounded ASCII `owner` identifiers (1–64 letters/digits/underscore/hyphen) to scheduling reservations, request tokens and cancellation receipts. Missing owner preserves the existing legacy scope behavior. Priority lanes remain query/media/maintenance/status/control; supersession and cancellation operate only within the same `(scope, owner)` domain. Bound retained owner domains and fail closed when capacity is exhausted; never evict cancellation watermarks and accidentally revive old work. Frontend runtime epochs use fresh UUID owners for search and batch. Tests must cover actual native/Python admission and cancellation, not only independent mocked promises. Rehome a retained player's owner without reviving old search epochs. Backend/native agents own disjoint protocol slices; parent owns frontend and player transfer.

## Validation focus

Duplicate-node views; draft/selection/scroll isolation; pin and origin reuse; main rehome; late search/preview completions after focus/close/replacement; subtree deletion; API replacement; complete-parent refinement; snapshot expiry and restore; one preview owner; no extra inference on focus; existing search-tree/history/policy tests preserved. Native drag and visual fidelity stay manual gates for later user testing.

# Logical library workspaces and exact result facets

Backend-only contract. No schema migration, scans, copies, or changes to existing
search snapshots. Frontend and Rust whitelist integration are owned separately.

## Worker methods

| Method | Parameters | Result | Lane |
| --- | --- | --- | --- |
| `list_workspaces` | `{}` | `{workspaces: Workspace[], activeId: string|null}` | status |
| `save_workspace` | `{id?: string, name: string, library_ids: string[]}` | Same as list | maintenance |
| `delete_workspace` | `{workspace_id: string}` | Same as list | maintenance |
| `select_workspace` | `{workspace_id: string|null}` | Same as list | maintenance |
| `search_result_facets` | Exactly one of `{session_id: string}` or `{tree_node_id: string}` | `ResultFacets` | query |

`Workspace = {id: string, name: string, libraryIds: string[]}`.
IDs are opaque backend-generated UUIDs. Names are trimmed, 1–120 characters.
Library IDs must be existing, nonblank strings, at most 200 characters, without
surrounding whitespace. Lists are deduplicated and sorted. Limits: 500 input IDs
per workspace/filter, 100 workspaces, 1 MiB UTF-8 persisted JSON. Duplicate names
are allowed; identity is the workspace ID. Updating an unknown ID is an error.
Deleting the active workspace clears `activeId`; selecting null clears selection.

The existing `app_settings` row keyed `library_workspaces_v1` holds
`{version:1, workspaces: Workspace[], activeId: string|null}`. Read/modify/write
uses one `BEGIN IMMEDIATE` transaction, including library existence validation for
the submitted/selected group only. List reads settings only, preserving missing
library IDs so the manager can display and repair them. Missing settings mean
empty workspaces; malformed state and unknown active group IDs fail closed.
Saving validates only the submitted IDs; another group's missing references do
not block creation, editing, or repair. Selecting a group with missing libraries
explicitly errors without changing selection. Selecting null always permits exit
from a group with missing libraries. Other valid groups remain selectable.
Deleting a workspace with stale references is allowed and never edits audio.

The frontend must await workspace state before its first browse, then explicitly
send the active group's `libraryIds` on each new search. Selection alone never
implicitly changes search scope. Session pagination and tree restoration retain
the executed scope even after workspace edits/deletion. Unsupported legacy RPCs
are errors, not empty state. Python `health.capabilities` advertises
`{libraryWorkspaces:1, searchResultFacets:1}`; native health may mirror this.

## Search filters and categories

- `libraryIds?: string[]`: union of named libraries, intersected with `libraryId`
  when both are supplied. `[]` is an empty scope, never all libraries.
- `ucsCategory?: string`: case-sensitive equality with the stored English primary
  `ucs_category`, not CatID, subcategory, or substring. Absent/empty means no filter.
- `ucsCategory: "__uncategorized__"`: null/empty primary category, including records
  without an `audio_details` row. The marker is reserved, not a category name.
- Filter arrays are copied/canonicalized in executed options and saved searches.
  Invalid or nonexistent IDs reject before inference/publication; no silent drop.

`ResultFacets = {total: number, categories: {category: string, categoryZh: string,
count: number}[], uncategorized: number}`. Categories sort by descending count,
then English name for ties; this never changes search result ranking.
`categoryZh` uses the existing dictionary and is empty when no translation exists.
Always `sum(categories.count) + uncategorized === total`.

Counts cover the full frozen session/tree membership, independent of visible page,
current workspace, and current availability flags. Identity validation and SQL
aggregation use the same read-only catalog transaction. Category metadata is read
at request time (not frozen at search time). Missing/expired/corrupt snapshots or
changed/deleted/rebound members error; there is no fallback to global facets.
Aggregation is batched SQL, not per-file hydration or inference. Tree reads do not
publish or evict memory sessions.

Existing `facets({filters?: SearchFilters})` now accepts validated filters, including
`libraryIds`, for workspace-scoped sidebar counts. Its response remains the legacy
`{categories, history}` shape with per-CatID category/subcategory rows. No filters
(or `{}`) retains the global behavior. `libraryIds: []` returns no category rows;
`libraryId` intersects the array. Invalid/unknown IDs error rather than falling
back to global counts. History remains global. This endpoint reads the current
available/eligible catalog; use `search_result_facets` for exact snapshot chips.

## Integration and verification

Add all five method names above to the Rust worker whitelist. Frontend filter
types must permit `string[]` for `libraryIds`. No Rust/frontend edits in this slice.

Implementation sequence: failing isolated Python tests; transactional settings
store and canonical filters; full-snapshot aggregation and worker registration;
focused plus related regression tests. Run one pytest process at a time with an
owned `E:/zhaoshangqi/AI/soundseeker-model-kit/.cache/pytest-workspaces-facets-*`
`--basetemp`; fixtures create synthetic libraries only.

Workspace/sidebar/recovery verification (2026-09-10): **62 passed in 211.06s**, one pytest run containing
both feature test modules plus five existing facets translation, eligibility,
pinned-read, and history compatibility tests. Report:
`.cache/workspaces-facets-recovery-final.xml`; basetemp:
`.cache/pytest-workspaces-facets-recovery-final`.
The missing-library recovery tests first reproduced four failures before the fix.
An earlier wider regression had 126 passes and one over-restrictive test-authorizer
failure; the corrected settings-only read check passes in the final run.
No frontend/native-runtime or real-catalog acceptance is claimed.

Final category-chip ordering change: the new ordering test first failed on the
old alphabetical order, then **19 result-facet tests passed in 34.32s**, including
count ordering, name tie-breaks, and unchanged snapshot/result ranking. Report:
`.cache/result-facets-order-final.xml`; basetemp: `.cache/pytest-result-facets-order-final`.

# Original SoundSeeker search tree / persistence audit — final bounded static audit

Status: **COMPLETE for the assigned bounded static-source audit on 2026-09-08.** The earlier pause was requested by the **parent task for an immediate intermediate conclusion**, not by the user. This report preserves that evidence and completes the requested source/provenance and frontend-behavior checks; native-backend and runtime unknowns remain explicitly open. This document does not complete or reduce the parent R0–R9/57 goal. No production source or implementation plan was changed.

## 1. Minimum confirmed conclusion

1. **Cross-restart full `resultCache` persistence is not established.** The examined frontend initializes `S.searchTabs` to `[]` and column active IDs to `null`. No serialization/restoration of that tree, its full result membership, scores, parent links, or active cursors was found in the examined paths.
2. **Do not replace that conclusion with “the tree persists node conditions.”** That also has not been established. The separate **saved-search** mechanism submits only `{query, name}` and later calls `rerunSearch(query)`. It does not submit a node tree, filters, parent scope, result IDs, or scores.
3. **There is a separate, partial history-ID mechanism.** The personal frontend adapter submits up to 50 result IDs for text/refine history, and up to 200 for internal/external audio similarity history. These payloads do not contain scores. Text-history activation uses the query-rerun path; non-text history can resolve saved IDs. Native backend durability, retention, completeness, ordering, and score restoration remain unknown.
4. **Live tree activation reuses in-memory results, not a durable full-library snapshot.** These arrays contain what the search returned; they are mutable, can be replaced on rerun, and are not proof of complete matching membership or frozen ordering.
5. **Static adapter boundary: `_h.refine` does not forward the parent's IDs.** The UI builds `file_ids`, but the shipped adapter concatenates ancestor queries and the new query and calls `search_inprocess` without `file_ids`. This proves a payload omission, **not that actual original results violate parent scope or that the native backend has no scope guarantee**. Neither a positive nor a negative native guarantee is established here. Evidence: `js/search.js` `_drillIntoCurrentNode` B[21202,23858); `js/endpoint-routes.js` `_h.refine`, including the exact invoke in B[1223,1794).

These are static-source findings, not runtime/restart observations. The native backend was not executed or inspected as source.

Contract boundary reported by the parent task: `docs/superpowers/plans/2026-09-08-persistent-search-tree.md` treats cross-restart persistence as an approved self-developed reliability enhancement and strict parent-result subsets as approved self-developed safety behavior. This audit does not present either as proven original behavior and does not change or weaken either approved behavior. The plan itself is outside this report's write ownership.

## 2. Isolation and provenance

- Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit`; treated as notGit.
- Owned output: this document only. No new audit logs or temporary files were needed.
- Original installation/executable stayed read-only. No GUI, browser, native application, DAW, clipboard, OLE, installation, network, authentication changes, index writes, or source-audio writes were performed.
- Every shell command started by sourcing `scripts/dev-env.ps1` in the E: workspace. Inspection used PowerShell/.NET, not Python. Cached JavaScript was never executed.
- Source output was restricted to bounded substring/byte windows or bounded identifier matches, never whole minified source lines. Two aggregated outputs exceeded the tool's output budget; later targeted windows recovered the relevant evidence.
- Initial provenance verification recorded `2026-09-08T15:05:24.3433773Z` (UTC).
- Actual executable: `D:\soundseeker\SoundSeeker.exe`, 80,462,848 bytes, SHA-256 `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`; matched the manifest.
- Manifest: `.cache/reference-soundseeker-2026-09-08/manifest.json`, 6,253 bytes, SHA-256 `3ad02a91b90b43d10d157ec85ca0b767991d80f4962d110de5aa9371f840ede5`.
- All **26** hash-bearing cached resources matched manifest lengths and SHA-256 values. All 26 were independently decoded in memory from the actual executable and matched their manifest decoded lengths/hashes.
- Final provenance recheck at `2026-09-08T15:17:03.2228117Z` (UTC): actual executable SHA-256 and size still matched the manifest; manifest SHA-256 and size still matched the earlier observation; **26/26** cached resources still matched their manifest decoded length/hash. The nine principal-resource hashes in the table below were included in this recheck. No mismatch was observed.
- Rechecked modification times (UTC): executable `2026-08-28T04:17:46.0000000Z`; manifest `2026-09-08T04:13:34.0513466Z`. The earlier 26 successful actual-executable decodes remain the embedded-resource evidence; no second decode sweep or native investigation was needed for finalization.
- Offset caveat: manifest `offset` points to the URI bytes, not the Brotli stream. The first direct-at-offset decode failed; reading the extraction helper established `streamStart = offset + ASCII byte length(uri)`. Rechecking with that rule succeeded for all 26. The helper itself was not executed.
- Manifest entries for `/js/drag.js`, `/js/virtual-table.js`, and `/js/search-core.js` report no validated embedded Brotli stream. That is an extraction gap, not proof of missing product functionality.

### Verified principal resources

Paths in evidence references below are resource paths relative to the reference-cache root, unless marked “embedded-only.”

| Resource | Decoded bytes | SHA-256 |
| --- | ---: | --- |
| `js/search.js` | 89367 | `d89aad64faf6903a1ce84dcd8f7a3914a14ee4495be1522296556c7796dba862` |
| `js/state.js` | 7233 | `dc025375aebd0868c85f140270fe6de7094e185a263e350952e70cc3393ba821` |
| `js/state-core.js` | 20188 | `267dba1ba69f5c676c0ceda6851dc9aadea3dcccc4ef426f1144f795a606a897` |
| `js/sidebar.js` | 123018 | `effdede554fa66ed2e06cff299c66c8ed0505db33190e2e6818d6e967ee0084f` |
| `js/integration.js` | 39777 | `09ca9076ff7827f65be94b70e43ddf61c58770a5534106b11990eedc43902b2b` |
| `index.html` | 169427 | `fcbd00bf65d1d9d77e5fa589f5cf580a9e5e100c947f18847e8f13c98c7835c3` |
| `js/endpoint-routes.js` | 18988 | `cce231228dada55230dce55a594a541303e63bcb58ec3bca3af62dd883e6b6f5` |
| `js/layout.js` | 70254 | `9a70749551d38c92b864ef40f77f13dec3aa730159681f893dfd98a8114477d3` |
| `js/table.js` | 71141 | `4db8da31c43a4b49abf743081301b6c4a92839c4b341704354e611872327eb02` |

Three imported/bootstrap dependencies were additionally decoded directly from the executable **in memory only**; the reference cache/manifest was not changed:

| Embedded-only resource | URI offset / Brotli start in executable | Decoded bytes | SHA-256 |
| --- | --- | ---: | --- |
| `js/search-tree-sort.js` | 61288800 / 61288823 | 1010 | `1a41896bba632a12e28c3c4621e77518a3f9195b484ac8954e89c214eb7b0d0e` |
| `js/random-order-state.js` | 62818643 / 62818668 | 1157 | `caf1ed849289357fc737026d7765cb50f5d103c7d0b87d6caa7d446f7d54e9f8` |
| `js/env.js` | 59885578 / 59885588 | 16222 | `c2419a15cf3ac39bd5878fa0d574aa83f8b913bc5596edcbd2cec4ce498b2d6c` |

## 3. Evidence coordinates

`B[start,end)` means zero-based, half-open **UTF-8 byte offsets in the decoded resource**, not JavaScript character offsets or executable offsets. Function names identify the bounded context; ranges may include adjacent code. Findings below are source-proven unless explicitly marked unknown or inference.

## 4. Node shape, creation, reuse, and scope

### Shape and identity

- `S.searchTabs` is a global flat array, not recursively nested node objects. Root nodes have `parentId:null`; children carry `parentId`; each parent carries `children:[nodeId,...]`.
- Ordinary `doSearch` roots are created with `id:tab-${Date.now()}`, `query`, `results:[]`, `loading:true`, `parentId:null`, `children:[]`, `fileIds:[]`, `collapsed:false`, `searchKind:'text'|'ai'`, and a JSON-deep-copy of `S.activeFilters`. Response assignment adds `totalCount`, replaces `results`, maps `fileIds` using `file_id || id`, and clears `loading`.
- Semantic children add `refineMode:'semantic'`, `searchKind:'ai'`; keyword children use `refineMode:'keyword'`, `searchKind:'text'`. Both retain parent and children links and a filter copy.
- Later UI capture can attach `uiState:{anchorFileId,selectedFileId}`. It is not a result snapshot or serialization version.
- No explicit node creation timestamp, expiry timestamp, schema version, backend session/snapshot handle, or per-node sort is present in these constructors. A timestamp inside the ID is not a TTL mechanism.

Evidence: `js/search.js` `doSearch` B[13394,17673), `_drillIntoCurrentNode` B[21202,23858), `_drillKeyword` B[26848,27917), `_captureCurrentTabUiState` / `_snapshotActiveTabUI` B[41680,42422); `js/state-core.js` initial `S` around B[3023,5136).

### Root reuse and mutation

- `doSearch` finds the first root matching **exact query and `searchKind`**, excluding similar/audio kinds. It is not deduplicated by a full immutable query-parameter key.
- If normalized filter arrays stringify identically, it calls `selectSearchTab` with no search request. Comparison retains array order and compares `type,op,value,values,min,max`; presentation labels are excluded.
- Different filters replace that root's filter copy and issue `/api/search`; results/IDs/count are overwritten in the same node. Existing children are neither deleted nor recomputed in that branch.
- A root search constructs `{query,top_k:2000,mode:'text'|'precise',auto_threshold:true,personalization_mode}` and optional `filters`. It does not put the current browse category/path/library/vendor directly into that request.
- The personal `_h.search` adapter forwards only `{query,mode,filters,personalizationMode}` to `search_inprocess`: `top_k` and `auto_threshold` are not forwarded. The actual native result bound cannot be inferred to be 2,000.
- `_forceResearch` removes only the active node and clears its active ID before `doSearch`; it does not repair parent/children links in that function. This differs from the regular subtree-delete operation.

Evidence: `js/search.js` `doSearch` B[13394,17673), `_forceResearch` B[6740,6913), `_buildApiFilters` B[57288,57575); `js/endpoint-routes.js` `_h.search` within B[0,1810).

### Child scope and reuse

- Semantic refinement chooses the current node's nonempty `fileIds`, otherwise IDs mapped from its returned `results`. It does not fetch additional pages or full backend membership first.
- It reuses an existing immediate child with exact query and `refineMode:'semantic'`, without comparing the child's filter copy or revalidating parent membership. Same query as the active ordinary node returns success without a new search.
- New UI request: `{query,file_ids,top_k:2000,auto_threshold:true,parent_query,personalization_mode,filters?}`. `parent_query` joins root-to-parent node queries with spaces.
- **Shipped personal adapter:** `_h.refine` instead calls `search_inprocess({query: parent_query + ' ' + query, mode: body.mode, filters: body.filters})`. It forwards no parent IDs, parent node ID, personalization mode, top-k, or threshold. The shown caller does not supply `mode`. Native scope enforcement or intersection is unknown; this payload contains no explicit parent-ID restriction. An actual scope leak or absence of a native guarantee is not demonstrated by this static finding.
- Non-personal `api` sends the original JSON body via HTTP. Its backend implementation and treatment of `file_ids` were not available.
- `_drillKeyword` directly filters `parent.results` in the frontend, derives child IDs, and does not invoke search RPC. It reuses an immediate child with the exact query and `searchKind:'text'`, without a filter comparison.
- `submitRefineSearch` can walk from a nonloading empty node to the nearest ancestor with results/IDs, activate it, then refine there. This is explicit ancestor fallback, not universally fail-closed empty-node scope.
- Semantic request errors remove the new child and its entry in the parent's child list, then adjust active state back toward the parent. Root failure instead retains the root object with `loading:false`; no durable error/expiry state is introduced.

Evidence: `js/search.js` B[21202,23858), B[26476,28306), `submitRefineSearch` B[75418,76684); `js/endpoint-routes.js` `_h.refine` within B[0,1810); `js/state-core.js` `api` B[7232,9314).

## 5. Activation, deletion, rename, and active views

- `S.activeSearchTabId`, `S.sort`, and `S.order` proxy to the **focused column's** `activeTabId`, `sort`, and `order`. Other columns can remain active on other nodes. The tree marks all column cursors and separately marks the focused cursor.
- `selectSearchTab` normally uses the stored `node.results`, updates the column's search view/query, restores the node's filter copy, expands the ancestor path, resets sort to `score/desc`, and may restore selected-file and middle-viewport anchor IDs. Missing anchors scroll to top. It does not rerun conditions.
- `_pathToNode` walks `parentId` with a visited-ID set. Rendering starts from roots and follows the parent's `children` IDs, ignoring missing child objects. `_collectSubtree` likewise follows `children` with a visited set. No general graph repair pass was identified.
- Ordinary deletion recursively collects the subtree, removes its IDs, and unlinks the direct child from its parent. Nonfocused, unpinned columns pointing into the deleted subtree are closed; surviving references have active IDs cleared. If the focused active node was removed, the parent is preferred; otherwise the first remaining root in array order, then first node, is selected.
- **Similar/audio exception:** `removeSearchTab` closes unpinned columns pointing at that node, clears remaining pointers, and removes only that node. It does not call `_collectSubtree`; a child already attached to such a root is not recursively removed in this branch.
- `clearAllSearchTabs` empties the array and clears every column's active ID. Search-view columns are blanked; the focused blank view can load browse. Returning via breadcrumb home instead clears the current selection/query and preserves the tree.
- `pushColumnSearchTab` makes similar/audio roots with `coltab-${Date.now()}-${sequence}`, a shallow copy of current results, `fileIds`, `searchKind`, `originSeed`, and `colId`; it does not supply a durable node ID.
- `openColumnFromNode` copies the node's result array and points the new/reused column at its node ID; it does not create a child node. Similar/audio activation also opens/reuses a result column from cached rows.
- No tree-node rename control or tree-query rename API was found in examined tree functions. `_startColumnRename` changes the **column's** `name` and `_renamed`, not node query/parentage or saved-search records. Saved-search display can use `name`, but `saveCurrentSearch` sends the query as the name and the examined list offers run/delete, not rename.

Evidence: `js/state.js` B[339,1815), B[3406,5846); `js/search.js` B[35876,41680), B[41680,47748); `js/layout.js` `openColumnFromNode` B[27823,28228), `_startColumnRename` B[35311,36156), `openOrReuseColumn` B[36156,40309), `closeResultColumn` B[43146,44026); `js/sidebar.js` B[106685,109887).

### Side-by-side columns, reuse, and rehoming into main

- With multicolumn enabled, `openOrReuseColumn` reuses only an **unpinned** column of the same kind with a truthy `originSeed` strictly equal to the requested seed. There is no query-only, node-ID-only, or result-membership equality test in that reuse branch. With no match it appends a new `col-${sequence}` column; this is not a new search-tree node.
- `openColumnFromNode` passes a shallow copy of the node results and **no `originSeed`**. Therefore, on the enabled-multicolumn path it opens another column even when that node already has a column. Both cursors may point to the same global tree node; no parent/child edge or result union/intersection is created.
- Similar/audio `selectSearchTab` does pass the node's `originSeed`, so an unpinned same-kind/same-seed column can be reused; a pinned column is not overwritten by that branch. Node activation then assigns the selected node ID to the returned column.
- With multicolumn disabled, `openOrReuseColumn` loads the seed results into the existing main column and focuses it instead of adding a lane. The caller sets its active node ID. This option does not serialize, delete, or merge tree nodes.
- `closeResultColumn` refuses a pinned target. Closing a non-main column removes that lane and its runtime/DOM references, not its search-tree node. Closing main with another lane present selects the first non-main column in array order and calls `_rehomeColumnIntoMain`; with no other lane it calls `_resetColumnToBlank`.
- `_rehomeColumnIntoMain` transfers the chosen lane's `kind`, `tab`, `view`, name, seed, pin, active node ID, selection/multiselection, sort, random baseline, and column widths into the main lane, removes the donor lane, resets loading flags, and increments the browse request sequence. It transfers the existing result/view objects: **no result union, node merge, reparenting, or search rerun appears in this function**. History/saved-list views specifically reload their lists afterward.
- `_resetColumnToBlank` clears the remaining column's results/view/active pointer; it contains no `S.searchTabs` deletion. Closing a lane and deleting a tree node are different operations.
- In the **similar/audio special tree-delete branch**, columns still pointing to the removed node have their active pointers cleared; pinned columns are not closed or explicitly blanked there. The branch does not recursively collect descendants, repair their parent links, or run the ordinary parent/root-selection fallback. These are exact branch boundaries, not a tested runtime claim about every subsequent UI update.

Evidence: `js/layout.js` `openColumnFromNode` B[27823,28228), `openOrReuseColumn` B[36156,40309), `_resetColumnToBlank` B[40758,41663), `_rehomeColumnIntoMain` B[41663,43146), `closeResultColumn` B[43146,44026); `js/search.js` `selectSearchTab` B[42981,44935), `removeSearchTab` B[46326,47510).

### View boundaries and mutable results

- Column view state includes mode/list view, query, category/subcategory/path/library/vendor scopes, hit map, page, total count, playlist state, random seed, loading flags, and blank state. Selected index, multiselection, sorting, pin/collapse, and active node ID are separate column fields.
- Node UI capture stores only selected/anchor file IDs. It does not capture the entire column view, sorting, multiselection, or active cursor for restart.
- `setColumnResults` assigns the supplied array. Normal tree activation therefore shares the node array with the column. `_sortFilesClientSide` sorts that array in place. Keyword children share row objects with their parent; similar/audio and fork paths shallow-copy arrays, not row objects.
- `_resultsStale` tests missing thumbnails or nonterminal index status, not elapsed age. `_rehydrateCurrentView` resolves at most the first 2,000 IDs, throttled at 1,500 ms; `_mergeHydration` modifies matching rows' metadata, not result membership. It never removes missing resolved rows in that merge.
- `_persistSortPref` is empty, `loadSortPref` returns false, and legacy `ss_sort_pref_search` / `ss_sort_pref_browse` keys are removed. Switching a normal node resets sort to score descending.
- Random-order restoration is a per-column, in-memory object baseline keyed by current view/node identity, with row-object identity checks. It is not a persistent result cache.

Evidence: `js/state.js` B[339,1815), B[4494,5900); `js/table.js` `_sortFilesClientSide` within B[10100,11260); `js/search.js` B[7935,9062), B[9951,10952), B[28675,29464), B[31369,33055); embedded-only `js/random-order-state.js` bounded contexts across B[0,1157).

## 6. Persistence surfaces and exact RPC boundaries

| Mechanism | Data / keys and calls | Confirmed restore behavior |
| --- | --- | --- |
| Live tree | `S.searchTabs`, node arrays/IDs/links; per-column `activeTabId` | Memory initialization is empty. No tree serializer/restorer found in examined paths. |
| Saved searches | `POST /api/saved_searches` with `{query,name}` → `save_search({query,name})`; GET → `list_saved_searches`; DELETE → `delete_saved_search({searchId})` | `loadSavedSearches` double-click calls `rerunSearch(record.query)`. No stored filters, ancestry, IDs, or scores are passed back. Existing same-process root reuse remains possible via `doSearch`. |
| Local recent queries | `localStorage['searchHistory']`, records `{query,ts}`; `SearchHistory._max=50` | Exact trimmed-query deduplication, newest first, oldest beyond 50 dropped. Dropdown reads 8 recent or 5 prefix matches and calls `doSearch`. No timestamp expiry check in `_load`; storage exceptions use in-memory fallback. |
| Native text/refine history | `add_history({query,resultCount,resultFileIds,resultType:'text'})`; IDs are JSON of first 50 returned IDs before falsy removal | `loadSearchHistory` routes text rows to `rerunSearch` even if IDs are present. No score payload. |
| Native non-text history | `add_history` with `similar_internal` / `similar_external`, first 200 IDs; internal also carries `sourceFileId` | Non-text history with IDs creates a new flat snapshot root and resolves IDs; internal history separately offers rerunning similarity from the source. |
| History resolve | UI `POST /api/history/snapshot/resolve` with `{ids,history_id?}` → `resolve_snapshot({fileIds})` | Personal adapter drops `history_id`. UI accepts returned rows and reports requested/found/missing. Exact native ordering, missing-ID handling, score recovery, and storage durability unknown. |
| Native history listing/deletion | `GET /api/history` → `get_history({limit:null or numeric query limit})`; row DELETE → `delete_history_row({historyId})`; clear → `clear_history` | No frontend-enforced native history record-retention bound established. These are not tree deletion RPCs. |
| Search mode / personalization | `ss_search_mode`; `ss_personalization_mode` | Scalar preferences, not node snapshots. |
| Layout / feature preferences | `soundseeker_layout`; `settings_history_enabled`, `settings_copilot_enabled`, `settings_multicol_enabled` | Layout holds geometry, table field order/visibility/widths, and `savedColumnLayout`, not the result-lane tree. |
| User settings | `UserSettings` maps search mode, history toggle, and layout to `/api/user/settings`; saves debounce 500 ms | Non-personal GET/PATCH can use backend settings. **Personal endpoint route is `noop`**, so it must not be claimed as native tree persistence. |
| Search-tree display order | `soundseeker_search_tree_sort` with optional `-dev` suffix | Only `newest_first` / `newest_last`; display reverses/copies sibling arrays, not timestamps. No node data is saved. |

Evidence: `js/sidebar.js` `loadSearchHistory` B[17487,22399), `rerunSearch` B[22399,22676), `_displayHistorySnapshot` B[22676,24956), saved-search functions B[106685,109887); `js/endpoint-routes.js` B[0,3650), B[3650,4070), B[5307,6550), B[7004,7358), B[17558,17800); `js/layout.js` `SearchHistory` B[61815,63095), layout load/save B[513,2315), preset construction/restoration B[49342,51709); `js/state-core.js` `UserSettings` B[14373,18646); `js/search.js` dropdown B[53123,55515).

Embedded-only `js/env.js` B[0,360) establishes prod/dev suffix handling; B[1337,1757) contains the tree-sort key; B[2180,2610) identifies shipped profile `personal` and app version `1.1.5`, setting `__SOUNDSEEKER_IS_SIDECAR__` for non-LAN profiles. This is shipped-source identity, not a live SKU/account observation. `js/search-tree-sort.js` bounded contexts across B[0,1010) establish scalar order persistence only.

The history snapshot constructor supplies `id,query,results,loading,parentId:null,children:[]`; it does not rebuild a historical tree or restore original parent links, full filter conditions, active-column layout, or node scores. The resolver's rows can represent only the submitted historical IDs. Whether the backend independently persists any additional data is unknown.

`rerunSearch` sets query/mode and calls `doSearch`; it does not explicitly restore historical search mode, personalization, filter set, or parent scope, nor explicitly clear refine mode. Therefore “rerun” does not prove reproduction of original search conditions, and same-process deduplication can select an already cached root rather than issue a fresh native request.

## 7. Bounds, eviction, batch, and lifecycle

- No maximum tree-node count, depth, LRU policy, result-byte budget, or time-based tree expiry was found in the examined constructors/mutators. This is a scoped negative finding, not a claim that the entire native program is unbounded.
- The 50-entry local recent-query limit and 50/200 historical-ID truncations are **not** live-tree eviction limits. Similarly, UI `top_k:2000` is not a proved native cap because the personal adapter omits it.
- `executeBatchSearch` trims nonempty lines, does not deduplicate or impose a line-count cap in the shown function, and appends all as roots with `tab-${timestamp}-${lineIndex}` IDs. Those constructors omit `searchKind`, `filters`, and `refineMode`; rendering falls back to AI styling.
- Batch immediately activates the first node in the captured focused column. `performBatchSearch` runs sequentially with `mode:'precise'`, `top_k:2000`, `auto_threshold:true`, and current personalization, but no active filter payload. It fills each node and updates the captured column only if it still exists and points to that node; global display changes additionally require focus.
- Batch and ordinary asynchronous calls have column/active-ID guards to avoid painting a different active view. The inspected batch loop contains no cancellation or skipping based on a removed tree node; no reinsert operation appears on response.
- `computeColumns` uses available width / 300 px to choose visible lanes. `_computeVisibleColumnIds` tracks `_widthEvicted` and lane MRU, favors focus/playback/pinning, hides/restores lanes, and does not evict search-tree nodes or delete their result arrays. `MAX_COLUMNS` is not evidence of a two-node tree bound.
- Initial `S` is browse mode, empty results/tree, null active ID; `state.js` creates one main column with a null active ID. `layout.js` invokes `loadLayoutSettings`; that loads presentation properties only.
- `index.html` `loadAppData` loads categories, conditionally browse, and stats. Reconnect calls `loadAppData`, whose guard avoids overwriting an existing search/list/playlist view. This is preservation of a still-live frontend view on reconnect, **not process-restart tree restoration**.
- No `beforeunload`/`pagehide` tree serializer, tree-expiry field, or IndexedDB tree path was identified in the six requested resources. Uninspected imported modules and native backend behavior prevent a universal absence claim.
- `sidebar.js` has a seven-day `ss.categories.v1` cache, but that is categories, not search nodes/results. `env.js` uses session storage for environment selection, not active tree state.
- `doSceneSearch` is a separate streamed scene-results display, unsupported in the personal sidecar path; the inspected function does not create a search-tree node.
- `integration.js` has no `searchTabs`, `activeTabId`, `parentId`, `localStorage`, `sessionStorage`, saved-search, history, or result-array reference. Its search-related usage sends `/api/search/action` with query/file/action/session for DAW-send telemetry. That session ID is not shown as a durable search-result snapshot handle; the personal route for this telemetry is `noop`.

Evidence: `js/search.js` B[33700,35479), B[13394,17673), B[17673,21202); `js/layout.js` B[10518,12363), B[15320,16899), B[60329,60669); `js/state.js` B[1815,3406); `js/state-core.js` B[3023,5136); `index.html` B[128723,131753); `js/sidebar.js` B[923,1370); `js/integration.js` around B[7336,7730); `js/endpoint-routes.js` around B[16796,17020).

## 8. Explicit unknowns / final audit boundary

- Native implementation of `save_search`, `list_saved_searches`, `add_history`, `get_history`, `resolve_snapshot`, and `search_inprocess`: physical storage location/schema, transaction durability, restart survival, TTL/retention/eviction, ID limits beyond frontend slicing, ordering, rank/score provenance, and missing-file/index-migration behavior.
- Whether any uninspected frontend dependency independently serializes/restores the live tree; none was found in the examined startup/tree/settings/column paths.
- Actual native enforcement of refinement membership, query combination semantics, result limits, and filters; the proven personal adapter payload does not carry parent IDs, but this alone establishes neither native enforcement nor its absence.
- Actual runtime race behavior, malformed/cyclic/orphan graph behavior beyond visible guards, disk-full/corrupt storage behavior beyond local catches, crash recovery, and cross-restart behavior. No runtime experiments were authorized or performed.
- Native-backend discovery and runtime experiments are outside the final bounded audit by explicit parent instruction; their absence does not prevent completion of this source-only report. No new backend search or additional resource decoding was performed during finalization.

### Final coverage disposition

| Requested area | Disposition |
| --- | --- |
| Executable, manifest, and resource identity | Checked again at finalization; original executable and manifest unchanged; 26/26 cached hashes/lengths match; earlier 26 in-memory executable decodes match. |
| Root/child construction and reuse | Proven constructor fields, matching predicates, filter-dependent root replacement, child reuse, batch constructors, and payload boundaries documented with function/byte coordinates. |
| Activation and result state | Proven per-column cursors, live-result reuse, ancestor expansion, filter restoration, sort reset, selection/anchor restoration, and hydration scope documented. |
| Ordinary and audio-special deletion | Separate control flow, descendant handling, cursor clearing, pin behavior, and selection fallback documented; no universal recursive-delete claim. |
| Side-by-side / column reuse / rehome | Proven seed-based reuse, ordinary node fork, disabled-multicolumn path, close-versus-delete distinction, and transfer into main documented; no union or tree merge inferred. |
| Rename, limits, persistence, restart | Column rename distinguished from node rename; explicit frontend limits/keys/RPCs documented; full-tree restart persistence and native guarantees remain unproven. |
| Production work / parent contract | No production source, parent plan, original assets, index, or cache files changed by this audit; this document is the sole written artifact. |

**Evidence boundary:** Results/cache persistence in the new personal application, prior isolated-search tests, and parent integration designs are not original SoundSeeker evidence and were not used to prove the original's persistence contract here.

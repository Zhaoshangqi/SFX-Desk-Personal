# Original result-column contract — bounded static audit, 2026-09-09

Status: **Complete for this source-only audit; no implementation or runtime acceptance claimed.** This supplies the next R2/R5 result-lane increment, not completion of R2, R5, R9, or the full 57-item goal.

## 1. Scope and provenance

- Read the master `docs/superpowers/plans/2026-09-08-full-fidelity.md` and prior `docs/verification/2026-09-08-search-tree-original-audit.md`. The master's remaining independent cursors, multicolumn, breadcrumb, and audio-node interaction work remains in scope for the parent implementation, not implemented here.
- Workspace is `E:\zhaoshangqi\AI\soundseeker-model-kit`, treated as **notGit**. The sole written artifact is this report, created with `apply_patch`; no temporary files were needed.
- Original behavior was inspected only as text in existing `.cache/reference-soundseeker-2026-09-08/js/*.js`. No original JS was imported/evaluated/executed, and no new resources were extracted. HTML/CSS resources were hashed for manifest verification, not interpreted for behavior or geometry.
- No local App integration/source inspection, production edits, builds/tests, GUI/browser/native-desktop/DAW operation, installation/configuration, network query, index access, or original audio/auth/license access. The only original-installation file read was `D:\soundseeker\SoundSeeker.exe`, for SHA/size verification. Shell inspection used PowerShell/.NET; no environment setup script was executed.
- Initial verification: **2026-09-08T18:34:44.0571613Z**, i.e. **2026-09-09 02:34:44 +08:00**. Actual executable: **80,462,848 bytes**, SHA-256 **`4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`**, matching manifest `source`, `bytes`, and `sha256`. Its observed modification time is `2026-08-28T04:17:46.0000000Z`.
- Manifest: **6,253 bytes**, SHA-256 **`3ad02a91b90b43d10d157ec85ca0b767991d80f4962d110de5aa9371f840ede5`**, identical to the prior audit. **26/26** hash-bearing cached resources match their manifest byte lengths and SHA-256 values; the cache contains **21 JS files**. The manifest still records extraction gaps for `js/drag.js`, `js/virtual-table.js`, and `js/search-core.js`.
- The prior report records executable-to-resource in-memory decoding. This audit independently rechecks the executable/manifest/cache hashes, **not** that decoding step. It does not reuse the prior report's additional embedded-only modules as newly inspected source.
- Final provenance recheck at **2026-09-08T18:43:38.2737265Z**: executable and manifest SHA/size unchanged; **26/26** cached resources still match. Report checks validated **82** resource-qualified byte ranges against file bounds and **25** exact function-start anchors against cached bytes. These are static evidence checks, not original-code execution or behavioral tests.

Principal behavior sources rehashed in this audit:

| Cached resource | Bytes | SHA-256 |
| --- | ---: | --- |
| `js/layout.js` | 70254 | `9a70749551d38c92b864ef40f77f13dec3aa730159681f893dfd98a8114477d3` |
| `js/state.js` | 7233 | `dc025375aebd0868c85f140270fe6de7094e185a263e350952e70cc3393ba821` |
| `js/search.js` | 89367 | `d89aad64faf6903a1ce84dcd8f7a3914a14ee4495be1522296556c7796dba862` |
| `js/table.js` | 71141 | `4db8da31c43a4b49abf743081301b6c4a92839c4b341704354e611872327eb02` |
| `js/keyboard.js` | 8754 | `ab46297bc1442e24ef232465bde886f096b4496f15d66ed0ebce6b783ee05ee1` |
| `js/detail.js` | 39422 | `f6241b02444bfd672922d6b7385d446788a539a38a035369219896ea2fd9f872` |

### Evidence coordinates

`B[start,end)` denotes zero-based, half-open **UTF-8 byte offsets in the decoded cached file**, not JS character positions or executable offsets. Paths below are relative to the cache root. Windows/.NET byte reads and bounded identifier/context scans produced these coordinates; original minified JS was never run. Ranges can include adjacent statements. A broad initial documentation read exceeded the output budget; relevant missing documentation sections were subsequently read in bounded slices. Source inspection used bounded windows rather than whole minified lines.

## 2. Short implementation-facing contract

1. A **result lane**, a **search-tree node**, and a **table field column** are different objects. Closing/collapsing/reordering lanes does not delete, merge, or reorder the global search-tree nodes.
2. Lanes use relative grid weights, initially `1fr` each. **300 px** is the lane-count threshold and adjacent-resize minimum, not a universal rendered minimum or a fixed lane width. There is no demonstrated two-lane cap.
3. Multicolumn defaults **on**. Turning it off actively closes other lanes, even previously pinned ones, and preserves the focused lane's content, rehoming it into `main` when necessary. Turning it back on does not restore closed lanes.
4. Normal node activation uses the focused lane. Explicit **open as new column** shallow-copies cached rows and, with multicolumn on, always creates a new lane because it supplies no origin seed.
5. Similar/audio node activation instead opens/reuses the first **unpinned same-kind lane with an exactly equal truthy origin seed**. Internal similar seeds are file IDs; external audio seeds are names/basenames, not content hashes or full paths.
6. Breadcrumb home clears the focused active-node pointer and current query, then calls `setMode('browse', {clearSidebarFilters:true})`; it preserves the search tree. Full browse/reset behavior inside `setMode` is outside the inspected cached-JS definition boundary.
7. Selection, results, sort, active-node cursor, and browse/list view state follow lane ownership; shared toolbar aliases follow focus. Explicit lane-ID controls can target another lane without focusing it. Focus is not playback ownership, and not every setting/filter is lane-local.

The following sections provide exact evidence and edge cases for each statement.

## 3. Lane width, minimum/maximum, and automatic hiding

### Geometry and resizing

| Operation | Exact source contract | Evidence |
| --- | --- | --- |
| Visible-lane budget | `computeColumns` reads the width of `columnsWrapper.closest('.content')`, otherwise its parent; the final fallback is `window.innerWidth || 0`. Budget is `max(1, min(columnCount, floor(width / 300)))`, treating an empty count as one. Missing wrapper returns one. | `js/layout.js` B[10320,12003) |
| Default width | `_colWeights` starts `{}`; each visible lane without a positive weight gets `1`. One lane uses `1fr`; multiple lanes use their individual weights plus `fr`. No fixed default pixel width or absolute pixel maximum is assigned here. | `js/layout.js` B[10518,12363) |
| Adjacent handles | One separator per adjacent **visible** pair. JS places it at the left lane's right edge minus wrapper-left minus **3 px**; its top is the rounded actual header height, falling back to **34 px**. It has `role=separator`, vertical orientation, and `tabindex=0`. CSS hit width is not established here. | `js/layout.js` B[12363,13871) |
| Mouse resize | Mousedown captures the pair's actual widths and pointer X. Each move computes `clamp(startLeft + deltaX, 300, pairTotal - 300)`. Preserve the sum of the pair's existing weights: `newLeftWeight = newLeftPixels / pairTotal * oldPairWeight`; right gets the remainder. Other weights are not rewritten. Mouseup removes document move/up listeners and clears cursor/selection styles; no lane-weight save is called. | `js/layout.js` B[13871,14726) |
| Keyboard resize | ArrowLeft/ArrowRight changes the pair's left width by **-24/+24 px**, with the same `300 .. pairTotal-300` clamp and weight conversion. Other keys return. | `js/layout.js` B[14945,15297) |
| Double-click | Splits the pair's current weight sum equally; it does not reset every lane. | `js/layout.js` B[14726,14945) |
| All-weight reset | `resetColumnWeights()` replaces the map with `{}` and removes localStorage key `soundseeker_columns_v1`; that function itself does not call `computeColumns` or `_applyColWeights`. No weight load/save call was found in the inspected layout module; the key occurs nowhere else in the 21 cached JS files. | `js/layout.js` B[11879,12003), B[15297,15392) |

**Bounds caveat:** the clamp is literally `Math.max(min, Math.min(max, value))`. With pairTotal below 600, the bounds invert and this formula returns at least 300; it is not a separately validated small-pair policy. Likewise, one lane remains eligible below 300 px, and later viewport resizing reapplies relative weights rather than re-clamping every lane. Therefore do not specify “every lane is always at least 300 px.” The JS sets wrapper/lane `minWidth=0`; final CSS/zoom/scrollbar geometry was not measured. `MAX_COLUMNS` is initialized to one and assigned one/two on close, but is not used as the opening or visible-budget cap in these functions. Evidence: `js/layout.js` B[10320,12363), B[14006,15297), B[43146,44026).

### Width-driven lane selection

- `_computeVisibleColumnIds` first uncollapses the focused lane. If every lane is collapsed, it uncollapses focus or the first lane. Existing `S._laneIds` is filtered to live uncollapsed lanes; without it, the initial set is the top budgeted lanes by rank. Focus is explicitly added and at least one lane is kept.
- Rank is additive: focused **100000**, playing **10000**, pinned **1000**, then MRU bonus `columnCount - mruIndex` if found. Sorting is descending score. These are numeric preferences, not absolute pin immunity.
- If too many lanes are selected, keep the highest-ranked budget and focus. Only a **decrease** in the budget pushes displaced IDs onto `_widthEvicted`; growth pops that stack to restore eligible IDs. It is not a generic “fill all spare slots from every hidden lane” pass.
- Nonvisible lane elements get `col-hidden`. The lane object, rows, node cursor, pin, selection, and tree remain. Rendering order is the surviving lanes' order in `S.columns`, not MRU/rank order.
- A pinned lane can still lose the width competition. No maximum live-lane/node count, hard memory budget, or eviction of results is introduced by this layout algorithm.

Evidence: `js/layout.js` `computeColumns` B[10518,12003), `_laneScore` / `_rankLanes` / `_computeVisibleColumnIds` B[15392,16899).

## 4. Reorder, pin, collapse, and close

### Reorder and tab navigation

- The navigation strip is cleared/hidden for fewer than two lanes; otherwise it represents **all** lanes, including width-hidden and manually collapsed ones, with focused/in-view/pinned/collapsed/playing classes. Clicking a tab calls `focusColumn(colId, {domFocus:true})`.
- Tab drag uses an in-memory dragged colId and target midpoint: left half means insert before, otherwise after. `reorderColumn` splices `S.columns`, re-appends lane DOM elements in that order, preserves each lane's `scrollTop`, recomputes layout, and rerenders search navigation. Main and pinned lanes are not excluded. It does not rewrite node links, merge results, or persist lane order.
- ArrowLeft/ArrowRight in the tab strip moves DOM focus/tabIndex with wraparound; that handler does not itself activate a different result lane. By contrast, Tab/Shift+Tab from the table surface calls `focusColumn` on the next/previous **uncollapsed** lane in array order, including lanes currently hidden by width. Interactive child controls are excluded from that table shortcut.

Evidence: `js/layout.js` `_renderColumnNav` B[16899,19703), `_bindColumnNavDnD` / `reorderColumn` B[19703,21389); `js/keyboard.js` B[4300,6430).

### Pin and manual collapse

- Pin toggles `pinned`, pin button ARIA state, visual class, and recomputes visibility. It prevents normal close and enabled-multicolumn seed reuse, while adding rank preference. It does **not** prevent manual collapse or disabling-multicolumn cleanup.
- Collapse leaves lane results and active node intact. It refuses when the count of **uncollapsed**, not necessarily visible, lanes is at most one, with the “至少保留一个栏” message. Otherwise it sets `collapsed=true` and removes the lane from `S._laneIds`.
- Collapsing focus selects the first remaining uncollapsed currently visible lane, otherwise the first uncollapsed lane. Expanding a collapsed lane simply calls `focusColumn`, which clears `collapsed` and updates visibility/MRU. This is separate from each search-tree node's own `collapsed` property.

Evidence: `js/layout.js` B[27823,29221), B[33486,34549), B[21389,22490); `js/search.js` tree-node caret B[38993,41680).

### Close and main-slot rehoming

- `closeResultColumn` returns for missing/pinned targets. Non-main close removes runtime/DOM references and its weight. If it held focus, fallback is first uncollapsed visible survivor, then first uncollapsed survivor, then first survivor (uncollapsing it). It stops playback only when the removed lane owns `S.playingColId`.
- Closing unpinned `main` chooses the **first non-main lane in current array order**, not the most recent/focused/first unpinned lane. `_rehomeColumnIntoMain` replaces that donor's array position with the main object and removes donor DOM/runtime.
- Rehome transfers kind/tab/results/view/name/origin/pin/active node/selection/multiselection/anchor/sort/order/random baseline/table-field width overrides/rename flag. It clears loading flags and increments `browseRequestSeq`; a playing donor's ID becomes `main`. The result/view objects are transferred, not unioned, copied into a new search, or reparented. History/saved list views specifically request their list reload.
- Rehome deletes the donor's **lane weight**, rather than assigning it to main. Do not promise exact donor geometry survives. Table-field overrides are transferred as data, but `_resolveColWidth` only consults overrides for non-main lanes, so a byte-for-byte transfer is not proof that main renders those widths.
- Closing the only unpinned main lane resets it to a blank browse view (`isBlank:true`), empty rows and null active node, unpinned/uncollapsed, default name sort ascending. It does not remove `S.searchTabs`, and this reset function itself does not call `loadBrowse`.
- `closeOtherColumns` closes non-main others first, then main when keeping a non-main lane; normal pin protection still applies. `closeColumnsToRight` uses array order, not screen X, and calls normal close for each target. Closing a lane is not calling `removeSearchTab`.

Evidence: `js/layout.js` B[22490,23265), `_resolveColWidth` B[2677,2885), `_stopColumnPlayback` / `_detachColumnRuntime` B[40309,40758), `_resetColumnToBlank` B[40758,41663), `_rehomeColumnIntoMain` B[41663,43146), `closeResultColumn` B[43146,44026).

## 5. Multicolumn enable/disable — destructive to lanes, not nodes

1. `copilotSettings.multiColEnabled` defaults `true`. Only the literal localStorage string `"false"` disables it at initialization. `_isMultiColumnEnabled()` returns `false !== copilotSettings.multiColEnabled`.
2. Toggle flips the Boolean, writes `settings_multicol_enabled` as `"true"`/`"false"`, and calls optional `UserSettings.save` with the same key/value. This establishes a frontend preference operation, not native persistence guarantees.
3. On **disable**, capture `getFocusedColumn() || S.columns[0]`, set **all other lanes' `pinned=false`**, then call `closeOtherColumns(kept.colId)`. If keeping a non-main lane, the now-unpinned main closes and rehomes the kept content into main. The kept pin survives that transfer. Other lane state is discarded, not just hidden; search-tree nodes remain reopenable.
4. On **enable**, the shown branch only changes/saves the setting and syncs the settings UI. It does not resurrect prior lane objects, create a second lane, or recover old widths/order.
5. While disabled, `openOrReuseColumn` loads into existing `main`, sets results/loading/sort/order/selected index/origin/search-view query/playlist-null/count, renders, and focuses main. It ignores main's pin for this overwrite. **This branch does not assign the requested `kind`, `tab.kind`, `name`, or clear `activeTabId`; callers may set the active ID afterward.** Do not silently substitute the richer enabled-reuse branch for this contract.

Evidence: `js/layout.js` initialization/getter B[60329,61815), toggle B[67667,69021), disabled/enabled open branches B[36156,39371), cleanup/rehome B[22490,22869), B[41663,44026).

## 6. Focused-column action ownership

| Surface | Proven owner / important qualification | Evidence |
| --- | --- | --- |
| Lane state | Each lane has its own results tab, view, `activeTabId`, selected index, multiselection/anchor, sort/order, random baseline, collapsed/pinned state, and field-width overrides. View includes query, browse category/path/library/vendor scopes, paging, playlist/list information, loading and blank state. | `js/state.js` B[339,1815) |
| Shared aliases | `S.activeSearchTabId`, `S.sort`, `S.order` are property proxies to the focused lane. `setFocusedColumn` first saves outgoing selected index/view, then switches exported table DOM references and `S.files`, `S.multiSelected`, `S.selectedIdx`, and legacy view fields to the incoming lane. It does not clone all rows or select every column. | `js/state.js` B[3406,4494), B[5421,5900) |
| Focus entry | `focusColumn` uncollapses target, sets focus, moves it to MRU front, recomputes visibility, updates shared result/query/sidebar/detail/navigation chrome, and optionally focuses the scroll surface. It does not call playback. Search input is not overwritten while being edited; similar/audio focus otherwise clears it. | `js/layout.js` B[31192,35311) |
| Table/header click | New result-lane root has capture-phase click-to-focus before descendant actions; main has capture-phase focus on its table container. Header click/Enter focuses its lane, excluding interactive controls. Cloned sortable headers call global `toggleSort`, which gets the focused lane. | `js/layout.js` B[23519,27353), B[34549,39371), B[60329,61375); `js/search.js` B[28675,30043) |
| Explicit lane actions | Header pin/collapse/close and random-restore pass a specific colId and stop click propagation. They are not “operate whichever lane is focused.” Row/context actions resolve explicit colId when supplied, falling back to focus; row Ctrl/Meta-click focuses that lane and requests similarity for that row's file ID. | `js/layout.js` B[23519,27353); `js/table.js` B[2395,3080), B[36874,37323); `js/search.js` B[32344,33055) |
| Selection/export | `clearMultiSelect` clears focus's selection. `_collectSelectedFilePaths` traverses `S.multiSelected` against `S.files`: focused selection, not a union of selections from all lanes. Context actions can retain their explicitly captured row ID. | `js/table.js` B[40031,40800), B[2395,3080) |
| Keyboard/playback | ArrowUp/Down and Enter pass the focused colId into movement/play. Tab cycling follows uncollapsed lanes. Global Space instead controls the active layer panel or global playback; focus must not be treated as the sole audio transport owner. Selecting a row calls the shared player loader even when its column was supplied explicitly. | `js/keyboard.js` B[1800,2430), B[4300,6430); `js/detail.js` B[17987,19050) |
| Results publication | `setColumnResults` writes the passed lane; shared results/selected/count aliases update only if it is focused. Text-refine success also checks that the captured lane still exists and points at that child before painting it, and checks focus before updating shared result chrome. This is not proof of equivalent guards in every similar/audio path. | `js/state.js` B[4785,5421); `js/search.js` B[21202,23858) |

**Not everything is lane-local:** `S.activeFilters` is absent from the lane view/proxy mappings. Ordinary node activation calls `_syncFiltersToTab` to copy that node's filters into shared `S.activeFilters`; `focusColumn` itself does not call that function. Search mode/personalization and refine-in-flight state also appear as shared inputs in examined search functions. Do not infer complete independent query-editor/filter/transport state merely from independent active-node cursors. Evidence: `js/state.js` B[339,1815), B[3406,4494); `js/layout.js` B[33486,34549); `js/search.js` B[13394,15900), B[21202,23858), B[42981,44935), B[73673,73997).

## 7. Node activation, explicit opening, and origin reuse

### Ordinary activation versus explicit fork

- `selectSearchTab` for ordinary nodes activates **the focused lane**, sets its search view/query/cursor, expands ancestor paths, uses `node.results` directly, restores node filters and optional selection/scroll-anchor UI state, then resets sort to score descending. It does not issue a new search request; optional stale-metadata hydration is a separate path.
- `openColumnFromNode(id)` calls `openOrReuseColumn({kind:node.searchKind || 'ai', name:node.query, seedResults:(node.results || []).slice(), sort:'score', order:'desc'})`, then assigns `activeTabId=id`. **No `originSeed` is passed**, even for an audio/similar node. With multicolumn enabled this bypasses seed reuse and opens another lane every time; when disabled it uses main.
- Fork creates no tree child/root, performs no node-ID deduplication, and performs no union/intersection/rerun. Multiple lanes can point at one global node. Array copies are shallow, so row objects are not independent immutable snapshots.
- The tree marks all lane cursors with `active` and the focused cursor separately with `active-focused`. Its fork button stops propagation and calls `openColumnFromNode`; ordinary row click calls `selectSearchTab`.

Evidence: `js/search.js` B[38399,41680), B[42981,44935); `js/layout.js` B[27823,28228), B[36156,39371); `js/state.js` B[4785,5421).

### Exact reuse predicate and seeds

Enabled-multicolumn reuse is the first array match of **truthy requested seed AND `!column.pinned && column.kind === requestedKind && column.originSeed === requestedSeed`**. Query text, active node ID, source lane, row membership, content hash, loading state, and visibility/collapse are not tested. A collapsed match is reopened by `focusColumn`; a pinned match causes creation of another unpinned lane. This is lane reuse, not node reuse.

The enabled reuse branch updates kind/tab kind/results/loading/name/origin/sort/order/selection, clears `activeTabId`, and sets search query/playlist-null/count before rendering/focusing. It does not reconstruct the whole lane state or clear every old view field/rename flag. New lanes use `col-${++S._colSeq}` and `makeColumnState`; neither opening branch enforces a maximum lane count. Evidence: `js/layout.js` B[36156,39371).

| Entry | Origin passed / subsequent tree behavior | Evidence |
| --- | --- | --- |
| Internal similar action | `searchSimilar(fileId)` uses the **file ID** as `originSeed`. It first opens/reuses an empty loading lane, then sends the similar request and fills that captured lane. Success calls `pushColumnSearchTab(lane, 'similar', fileId)`. A repeated action can reuse a lane while appending another root node. | `js/table.js` B[61862,64095) |
| External File audio search | `startAudioSearch` uses `_audioSearchFile.name`, not content identity. Success eventually calls `pushColumnSearchTab(lane, 'audio', name)`. | `js/search.js` B[78594,81384), B[81471,82747) |
| External path audio search | `handleAudioSearchDropPaths` chooses only the first supplied path and derives `path.split(/[\\/]/).pop() || path` as the seed. Thus different directories with the same basename are indistinguishable **to this reuse predicate**. This does not prove equal audio/search results. | `js/search.js` B[82747,84192) |
| Similar/audio tree activation | `selectSearchTab` passes that stored node's kind, query, shallow-copied rows, and stored `originSeed`, then binds its ID to the returned lane. This loads cached rows rather than reissuing similarity; pin and seed rules still apply. | `js/search.js` B[42981,43680) |
| New similar/audio root | `pushColumnSearchTab` appends a root with `coltab-${Date.now()}-${sequence}`, copied results, mapped file IDs, kind, seed, colId, `parentId:null`, and empty children. No root deduplication is present in this function. | `js/search.js` B[44935,45448) |

Starting ordinary `doSearch` while a similar/audio lane is focused requests an AI-kind lane with null seed, so enabled multicolumn opens a new lane. Its refinement dispatch occurs **before** that special-kind branch: do not claim every submission while focused on audio necessarily opens a lane. Explicit refine uses the focused active node, and semantic submit can select a nonempty ancestor of an empty nonloading node. These source behaviors do not replace the parent's approved strict-scope safeguards. Evidence: `js/search.js` B[13394,15900), B[75418,76684).

**Async boundary:** the inspected similar/audio response functions retain a lane object but do not show the same lane-existence/active-node or request-generation guard as ordinary semantic-refine success. Reuse happens before the await and failure calls close on that lane ID. Ordering of repeated same-seed requests, close/rehome during an outstanding request, and failure against a newly pinned/reused lane are **runtime-unverified risks**, not demonstrated runtime defects. Do not infer stale-response safety from the reuse predicate alone. Evidence: `js/table.js` B[61862,64095); `js/search.js` B[78594,81384), B[81471,84192).

## 8. Breadcrumb home is not clear-all

- Breadcrumb is shown only when shared/focused mode is search and the active ID resolves to a nonempty root-to-node path. `_pathToNode` follows `parentId` with a visited set. Each segment displays query and loading/row count, and clicking it calls `selectSearchTab` for that node.
- Home label is `全部 ${S.libraryTotal}` when that count is positive, otherwise `全部`. It is the library-total label, not the sum of visible lanes or current node count.
- The handler is exactly: clear `S.activeSearchTabId`; clear `S.searchQuery`; clear the input through `_setSearchInputValue`; call `window.setMode('browse', {clearSidebarFilters:true})`; call `renderSearchNav()`.
- The active-ID assignment is a **focused-lane proxy**. The handler contains no `S.searchTabs` deletion, no other-lane cursor loop, no column close, and no subtree mutation. It does not directly clear row selection/multiselection or shared `activeFilters`. Do not interpret “clear drill selection” as proof that every selection field is cleared.
- Definition searches across the 21 cached JS files found the home call but no `setMode` definition/assignment. The referenced function may be bootstrap/HTML or another unavailable dependency. Because HTML/bootstrap behavior was not expanded in this JS-only audit, actual sidebar-filter reset, browse request/results replacement, loading timing, and any further side effects of `setMode` remain **unknown here**. The proven contract is the explicit call/options plus preserved tree in this handler, not a measured “all files loaded.”

Evidence: `js/search.js` `_pathToNode` / `renderSearchNav` / `renderBreadcrumb` / `_exitDrillToBrowse` B[35876,38399); focused proxy `js/state.js` B[3406,4174).

## 9. Table-field columns are a separate layout system

This section prevents accidentally applying lane bounds to metadata fields; it is not a full metadata-column feature audit.

- Field resizing uses `Math.max(field === 'num' ? 48 : 30, startWidth + deltaX)` and shows no fixed maximum in that manual handler. These **48/30 px** minima are not the **300 px** lane minimum. The number field compensates for an extra **24 px** when multiselection is visible; automatic digit need is **48..66 px**, but a user's preferred number width can exceed 66.
- Main's field widths live in `S.layout.columns` and propagate to lanes without an override. Non-main field resizing writes that lane's `columnWidths` only; wave width is special, shared and adaptive even when dragged in a secondary lane. Main/wave changes call `saveLayoutSettings`; a secondary ordinary-field width does not use that save branch. Adaptive fit/wave final geometry is outside this lane-focused audit.
- Field order/visibility are shared `S.layout.columnOrder`/`S.layout.columns` and saved under `soundseeker_layout`, not lane order/weights. Field header reorder delegates pointer gestures to the imported, uncached `pointer-reorder.js`; exact drag threshold/cancel behavior there is unknown. Its callback reorders all lanes' field headers/colgroups and saves. Name visibility cannot be disabled by `toggleColumnVisibility`.
- Saved-column-layout presets contain field order, visible/width values and `fitToWindow.userEverSized`, not result-lane objects or node cursors. Restore/reset clears secondary field-width overrides. A layout preset is not a lane/tree persistence mechanism.

Evidence: `js/layout.js` B[513,2315), B[2315,4068), B[45001,45692), B[47137,51709), B[56301,57709), B[58822,59157).

## 10. Unknowns and parent handoff

| Requested area | Disposition / remaining boundary |
| --- | --- |
| Original identity | Actual exe, manifest, and 26 cached lengths/SHA values freshly matched; no executable resource decode or native program execution in this audit. |
| Width/min/max/resizing | Exact JS lane budget, weights, pair clamp, keyboard step, reset, and width-hidden selection established. CSS hitbox, actual rendered pixels, DPI/zoom/scrollbar and narrow-pair behavior are not visually verified. |
| Reorder/collapse/pin/close | Exact lane-array ownership, manual versus width hiding, pin exceptions, focused fallback, and main rehome established. No lane persistence or result merge inferred. |
| Multicolumn | Default/storage flag, disable-unpin/close/retain behavior, enable-no-restore, and disabled-main overwrite differences established. Native user-settings durability is not proven. |
| Home | Focused pointer/query reset, browse call with clear-sidebar option, and no tree deletion in handler established. `setMode` implementation and complete browse side effects remain outside the cached-JS definition boundary. |
| Action ownership | Lane state/proxies, explicit colId controls, focused toolbar/selection/export, separate global playback, and global filter caveat established. Runtime event-order/accessibility and delayed-keyboard/audio races are not accepted by source inspection. |
| Nodes/similar origins | Ordinary activation versus seedless fork versus kind+seed reuse established, including pin exception, filename/basename collisions, and roots appended after new similarity execution. Native retrieval equivalence, backend limits, audio identity, and concurrent-response safety remain unverified. |
| Integration | Parent owns local App integration and tests. No local production module was inspected/changed here; no implementation mapping or pass claim is substituted for that work. |

Suggested parent regression cases derived from the source contract: independently activate two cursors; fork the same ordinary node twice; distinguish forked audio from audio activation; reuse same seed/kind only when unpinned; test same-basename external origins; disable while focus is pinned/non-main and while other lanes are pinned; re-enable without resurrecting lanes; collapse with one uncollapsed lane; shrink/grow with focus/play/pin/MRU competition; reorder main away from first position before closing; resize an adjacent pair by pointer/24-px keyboard/reset; home without deleting any node; distinguish explicit header actions from shared focused toolbar actions. Async response guards, persistent lane layout, content-hash seeds, or stricter scope guarantees added by the personal application must be labeled independent safeguards where they exceed this source evidence.

Only this report belongs to the audit write set. No production acceptance gate or parent plan status is changed.

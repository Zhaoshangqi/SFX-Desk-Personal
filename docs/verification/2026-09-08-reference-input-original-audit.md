# R2C external reference input and audition: original static audit

Date: 2026-09-08. **Static evidence increment only. Not runtime acceptance, R2C completion, or completion of the approved full-fidelity goal. `full57` preserved; `original native unknowns not guessed`.**

## Boundary and method

- Audit target: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08`. Read its manifest, hash cached resources, and inspect only bounded text around input/playback symbols and their dependencies. Extracted JavaScript/HTML was treated as data, never executed, imported, rendered, or opened in an app/browser.
- Every terminal command first dot-sourced `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\dev-env.ps1`; its existing E-drive cache/temp environment was retained. No install, authentication/configuration repair, production edit, desktop/clipboard control, application launch, audio playback, test, build, or packaging operation was performed. The only authored artifact is this document. A preflight team-index query failed on sandbox authentication; it supplied no behavioral evidence.
- The sole original D-drive file read for this audit was `D:\soundseeker\SoundSeeker.exe`, for size/SHA-256 verification. Original installation/index/source audio remained read-only; no audio was opened or copied. This was not a fresh extraction or native-code analysis.
- Source snippets were bounded substrings, not whole minified lines. All offsets below are **zero-based UTF-16 character offsets in decoded UTF-8 text**, with half-open intervals `[start,end)`; they are not byte offsets. Manifest embedded-resource offsets are separate byte provenance.
- The checkout did not expose a Git repository to `git --no-optional-locks status`; no Git diff or whole-production-tree immutability claim is made. Resource/EXE hash checks are the integrity evidence, not a filesystem-wide write monitor.

## Integrity and source hashes

Manifest: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\manifest.json:1`.

| Source | Bytes | SHA-256 | Evidence |
| --- | ---: | --- | --- |
| Manifest | 6253 | `3ad02a91b90b43d10d157ec85ca0b767991d80f4962d110de5aa9371f840ede5` | Fresh hash; no parent manifest digest supplied |
| `D:\soundseeker\SoundSeeker.exe` | 80462848 | `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839` | Fresh size/hash match manifest, not merely inherited `sourceUnchanged:true` |

All **26 successfully cached resources** matched both manifest byte length and SHA-256. Hashing the inventory did not entail interpreting unrelated resource contents. The 29 manifest entries also include three explicit extraction failures: `/js/drag.js`, `/js/virtual-table.js`, `/js/search-core.js` each say `No validated embedded Brotli stream found`. These are unavailable evidence, not proof of absent original functionality.

Relevant sources used for the contracts below (IDs also identify substring evidence):

| ID | Absolute cached source | Bytes | SHA-256 |
| --- | --- | ---: | --- |
| A | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\app-shell.html` | 335635 | `99d39f25fb4bea97c96afc0c4d41d338bf73906a45882e994eb2fefc703437bf` |
| H | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html` | 169427 | `fcbd00bf65d1d9d77e5fa589f5cf580a9e5e100c947f18847e8f13c98c7835c3` |
| S | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\search.js` | 89367 | `d89aad64faf6903a1ce84dcd8f7a3914a14ee4495be1522296556c7796dba862` |
| P | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\player.js` | 63547 | `739d3e925185b3a2d8ccc5a7fd8bcc2eb685fbdb7f0c91566c1c075e41e02cac` |
| D | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\detail.js` | 39422 | `f6241b02444bfd672922d6b7385d446788a539a38a035369219896ea2fd9f872` |
| T | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\table.js` | 71141 | `4db8da31c43a4b49abf743081301b6c4a92839c4b341704354e611872327eb02` |
| K | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\keyboard.js` | 8754 | `ab46297bc1442e24ef232465bde886f096b4496f15d66ed0ebce6b783ee05ee1` |
| C | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state-core.js` | 20188 | `267dba1ba69f5c676c0ceda6851dc9aadea3dcccc4ef426f1144f795a606a897` |
| V | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state.js` | 7233 | `dc025375aebd0868c85f140270fe6de7094e185a263e350952e70cc3393ba821` |
| L | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\layout.js` | 70254 | `9a70749551d38c92b864ef40f77f13dec3aa730159681f893dfd98a8114477d3` |
| TC | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\tauri-config.js` | 20061 | `c9b4599892cdb640911c4d64ecf9f9bb89d1506b7d9417800376bf4de6ff56c3` |

## Observed input contracts

“Observed” here means explicit in the hashed static resources, not an observed mouse gesture or successful native operation.

| Contract | Concrete source behavior | Evidence |
| --- | --- | --- |
| Entry and intended drop target | Top-bar `#btnAudioSearch` opens `window.showAudioSearchModal()`. `#audioSearchModal` contains `#audioSearchZone.upload-zone`, a hidden `#audioSearchFileInput`, filename/KB information, a disabled Start button, and Close. This is a reference-search modal, distinct from the add-to-library UI. | H `[10571,10972)`, `[58900,60650)`, `[146290,146805)` |
| Activation/feature gate | If `window.hasFeature` exists and rejects `audio_search`, opening attempts `showUpgradeModal` and returns. Otherwise opening clears `_audioSearchFile`, hides information, disables/resets Start, clears the file input, and adds modal `active`. Hiding only removes `active`; it does not itself clear the reference or cancel a request. | S `[74739,75467)` |
| DOM File drop and picker | `handleAudioSearchDrop` prevents the default drop, removes `drag-over` from the current target, and passes only `Array.from(dataTransfer.files || [])[0]` to validation. The picker likewise uses only `target.files[0]`; its HTML input has no `multiple`. Empty lists do nothing. No URL/text/path-string parsing or directory traversal is in these handlers. | S `[75467,75753)`; H `[60000,60140)` |
| File validation | Last filename suffix is lowercased and must be `.wav`, `.mp3`, `.flac`, `.aif`, `.aiff`, or `.ogg`. Reject `size > 31457280` and `size === 0`. Accepted file is stored in `_audioSearchFile`; filename/KB display becomes visible and Start is enabled. No MIME sniffing, decode, or duration check occurs in this setter. An invalid replacement returns before clearing a previously valid selection, so the old file can remain selected. | S `[75753,76580)` |
| Size/duration distinction | UI advertises 60 seconds / 30 MB. File validation actually uses 30 MiB; the sidecar submission branch adds `size > 10485760` rejection, i.e. 10 MiB. Thus a sidecar file can be accepted by the selector and rejected on Start. Exact size limits are inclusive. The advertised 60-second limit has no enforcement in the inspected reference handlers. | H `[59680,60460)`; S `[75753,76966)` |
| File submission is separate | Selecting a File does not call search. `startAudioSearch` requires `_audioSearchFile` and `S.serverReady`; it disables Start, switches to search mode, opens/reuses an audio results column, then hides the modal. `startAudioSearchWithFile(file)` is a different programmatic entry: it sets the variable and immediately starts, bypassing `_setAudioSearchFile` validation, but still encountering Start's sidecar-size/readiness checks. | S `[76580,79287)` |
| Sidecar byte contract | Reads the File's `arrayBuffer`, converts bytes to a numeric array, and invokes `search_audio` with `{audioBytes, fileName, maxResults:30, minScore:null}`. Invoke is resolved from current/parent/top Tauri internals. This branch passes bytes, not a source path, start/end time, selected library, or current-result scope. | S `[77400,78065)` |
| Server byte contract | Appends the File under multipart field `audio`; POSTs to `${S.baseUrl}/api/search/audio?max_results=30`, with optional Bearer token. 401 clears token/opens authentication/closes the results column; 402 closes it and requests upgrade; other errors close it and show a friendly message. This is a distinct remote/server mode, not evidence of local-only processing. | S `[78000,79200)` |
| Native path helper | Exported `handleAudioSearchDropPaths(paths)` considers **only `paths[0]`**, lowercases its final suffix against the same six extensions, requires invoke and `S.serverReady`, derives display name using either slash separator, then immediately invokes `search_audio_by_path` with `{path: firstPath, maxResults:30, minScore:null}`. No separate Start confirmation is used within this helper. | S `[80549,81896)`, `[85000,85120)` |
| Accepted path boundary | The path helper forwards the original first string unchanged. It does not call `TauriConfig.mapToClientPath`, stat the path, validate an absolute path/root, measure byte size/duration, normalize a URI, iterate later files, or enforce the selector's 30/10 MiB limits. This describes the **UI prefilter**, not native acceptance of relative/UNC/long/missing/directory/URI paths or unsupported codecs. A bad first item is not replaced by a later good item. | S `[80549,81896)` |
| Results are search results, not the reference | `_applyAudioSearchResults` publishes response `results`, search-mode view, descending-score column metadata and `selectedIdx=-1`. It does not insert the external file as a playable library row. Column title may use the first result filename rather than the reference name; search-tab seed/history still uses the input filename. Sidecar nonempty results attempt `add_history` with `resultType:"similar_external"` and result IDs. Therefore “reference not stored” must not be expanded into “nothing is persisted.” | S `[79287,80549)`; V `[4780,5440)` |

`maxResults:30` and `minScore:null` are bridge arguments, not proof of native threshold formula, decoder length policy, ranking fidelity, or guaranteed result count. No original threshold is inferred here.

## OS drop routing: proven envelope, missing final delivery

1. A `[109700,111930)` registers Tauri custom events through `plugin:event|listen`, target `{kind:'Any'}`. `soundseeker://drag-enter` / `drag-over` show the shell overlay; `drag-leave` hides it. `soundseeker://drop-ingest` hides the overlay and accepts either a path array or `{paths,x,y}`. The native emission code is not present.
2. A `[115242,116974)` defines `_dispatchDropIngest(paths,pos)`: ignore non-array/empty input; suppress the same `paths.join('|')` for less than 1000 ms; route Tools to `frame-tools` with `{type:'soundseeker:drop-paths',paths,pos}`. For SFX, route to `frame-sfx` with `{type:'soundseeker:drop-ingest',paths}`. Other modules switch to SFX before that latter route. **SFX receives no drop coordinates in this envelope.**
3. Delivery is `frame.contentWindow.postMessage(msg, window.location.origin)`, immediately and again on the next iframe `load`, with the load listener removed after 2000 ms. This is a resend mechanism, not proof of exactly-once receipt. Overlay timeout is 30000 ms in A `[117183,117995)`.
4. A `[112250,113270)` separately relays `self-drag-over`, `self-drag-leave`, and `self-drop`, only while SFX is active; it converts physical coordinates using DPR and iframe bounds. These outgoing/self-drag messages are **not** the same reference-search path contract.
5. H `[63460,64240)` imports `./js/upload.js`; A's comments identify it as the SFX incoming-drop receiver and mention modal-specific routing. **That file is not cached and has no manifest resource entry.** H `[148476,148580)` also loads `js/csp-bindings/index.js`, likewise uncached/unmanifested. Reference DOM controls have `data-csp-h` 90/91/92/93, but the binding implementations cannot be inspected here.

**Consequence:** The modal drop-zone markup, exported handlers, and shell message envelope are independently proven. The intervening native/DOM dispatch wiring is not. Do not claim that dropping anywhere in the window, only inside the zone, or over a particular result column definitively starts reference search rather than ingestion. Do not claim verified drag-hover styling, modal priority, receiver source validation, picker click wiring, or native path-helper reachability from an actual OS drop. The shell comment is supporting intent, not the missing receiver's implementation.

## Preview, play ownership, and activation

### Reference preview is not established

- The inspected reference modal contains no audio element, preview waveform, Play/Pause button, or transport ownership field. Its accepted-file display is filename and size. S `[74611,81896)` contains **zero** occurrences of `loadBlob`, `loadFileIntoPlayer`, `loadAndPlay`, `playAudio`, `togglePlay`, `playbackEngine`, or `stopAudio`. This bounded negative finding proves no direct preview call in that section, **not** absence of preview throughout the original application or missing bindings.
- `_audioSearchFile` is search-input state, not `S.currentFile` or `S.playingId`. Neither File selection nor `handleAudioSearchDropPaths` explicitly takes playback ownership, stops current playback, or queues reference audition. New results reset selection rather than explicitly autoplaying a first match. Layout helpers may focus/reuse a results column; that must not be confused with making the reference the current playable file.
- P `[7889,9631)` does expose a general `loadBlobIntoPlayer`/`window.Player.loadBlob`: it cancels a prior fetch/load, stops the current Web Audio source, decodes the Blob, creates a synthetic `blob:...` ID, sets `S.currentFile` with `_temporaryBlob:true`, sets `S.playingId`, fills waveform/metadata, and returns metadata. It does **not** call Play. P `[3800,4070)` makes `_getAudioCtx()` return null in Tauri; therefore this exact Blob loader throws `playback_audio_context_unavailable` in that branch. It is not evidence of a working native reference-preview loader.
- Exact-symbol discovery across the cached HTML/JS found `loadBlobIntoPlayer` only in P's implementation/exports/wrapper; no reference-input call site was found. `window.Player.loadFile` in P `[58420,58620)` is a warning-only Web stub. Do not use either exposed name to assert native preview capability.

### Result audition uses the shared player

| Contract | Evidence and qualification |
| --- | --- |
| Selected row vs playing owner | D `[17546,18066)` updates column/global selected index, row highlight, and calls `window.loadFileIntoPlayer(result)`. P `[5650,7510)` sets `S.currentFile`, loads the buffer, and stops/reset playback when switching IDs. Thus selecting another row can interrupt the current shared player even without an explicit Play gesture; it is not an independent preview lane. |
| Explicit playback intent | P `[39170,39900)` `loadAndPlay(index,colId)` sets `S.playingId`, `S.playingColId`, `_playIntent=true`, updates loading/highlights, and awaits `selectRow`. P `[7300,7520)` consumes that intent only when a buffer is available, then calls `playAudio`. `_loadToken` checks reject stale buffer results. These are UI guards, not proof of native cancellation or race-free playback. |
| Click/double-click | T `[35815,36280)` focuses the addressed column; Ctrl/Meta-click searches similar and Shift-click performs multiselection. Otherwise `playbackTrigger==='click'` calls `loadAndPlay`, else `selectRow`. T `[15900,16200)` binds double-click to `loadAndPlay` in non-click mode. C `[4670,5200)` defaults the persisted trigger to `dblclick`; `autoAudition` separately defaults true. Neither default proves automatic reference audition. |
| Focus vs owner | L `[32891,33911)` focuses a column and refreshes details/navigation. L `[35525,37995)` opens/reuses by unpinned `kind` plus `originSeed`, or main column in single-column mode, resetting selection and focusing it. P's playback owner remains `playingColId`; focus alone is not a reference-audio owner. Filename-based `originSeed` is not full-path identity. |
| Global Play | P `[41957,42795)` prefers a currently selected row if its ID differs from `S.currentFile`, otherwise toggles current/pending playback. With no current file and nonempty focused results, it loads index `max(0,selectedIdx)`. A generic Play action can therefore audition a result, not the externally supplied reference. |
| Space | K `[1865,2260)` gives an expanded nonempty layer panel priority, otherwise calls shared `togglePlay`. K `[3780,4250)` intercepts Space in capture phase outside text-edit/select/IME contexts, with a specific random-restore-control exception. K around offset 8336 accepts parent `soundseeker:relay-space`. This is not a dedicated reference-preview shortcut and does not establish every modal/focus/native-key interaction. |
| Backend playback boundary | P `[9631,11240)` uses `window.playbackEngine.loadFile(id,pathOrUrl)` in Tauri. It chooses HTTP streaming by file ID when configured; otherwise requires `S.currentFile.file_path` and optionally maps it through TC `[3519,3830)`. This **result-playback** mapping must not be attributed to the native reference-search path helper, which does not call it. |
| Other playback lanes | P `[39900,41550)` requests `LayerEngine.stopAll` and optional `stopCandidatePlayback` when main playback starts. The candidate implementation is not established by this cache. These hooks show coordination intent, not proven exclusive audio ownership across all native/layer/candidate systems. |

The entrypoint imports `./js/playback-engine-bootstrap.js` at H `[62680,63020)`, but that bootstrap is not cached/unmanifested. The native adapter implementation is also not established here. Cached `/js/playback-engine.js` cannot substitute for the actual missing bootstrap/native implementation solely by its filename.

## Explicit unknowns / gates still open

1. **Native drop delivery:** actual OS path ordering/payload types, modal hit testing, DOM-vs-native drop interception, receiver trust checks/deduplication, and the route from `soundseeker:drop-ingest` to `handleAudioSearchDropPaths` remain unknown without the missing receiver/native evidence. No Explorer gesture was performed.
2. **Native acceptance:** existence/permission handling, UNC/relative/long/Unicode paths, symlinks, directory drops, file URLs, temporary DAW exports, MIME/content mismatches and codec support cannot be inferred from a suffix whitelist. The path helper has no visible size/duration check; that is not proof that native permits unlimited size/duration.
3. **Search processing:** 60-second enforcement, truncation/window choice, channel/downmix/sample-rate handling, native minimum-score default, actual top-k policy, scope selection, cancellation, response ordering and full ranking quality remain unverified. No native constants/formulas are reconstructed from bridge names.
4. **Reference audition:** no proven reference-specific preview transport, automatic audition, waveform, gain/seek/loop behavior, native Blob/path preview adapter, or restoration of previous playback on close/error. The general Web Blob loader is not a verified reference feature. Any R2C preview implementation must be labeled independent policy until corresponding original evidence is obtained.
5. **Ownership and concurrency:** the reference functions contain no `AbortController` or visible per-reference generation guard. They use one mutable `_audioSearchFile`; the native-path helper launches immediately. This does not prove a runtime race, but stale-response/reference replacement/duplicate-submit behavior must not be claimed solved or faithfully reproduced from these snippets. General player load tokens do not establish search request ownership.
6. **Persistence/privacy/activation:** local-only privacy text and server non-retention text are UI promises, not an audited backend retention contract. Sidecar search-result history is explicitly attempted. Native licensing/SKU enforcement, path security checks and current user/device settings were not executed or inspected.
7. **Acceptance:** no native audio-device behavior, actual sound quality, latency, desktop smoothness, DAW interoperability, or original-versus-personal A/B comparison was tested. This document changes no production behavior or approved R0–R9/57-feature scope and closes no manual/runtime gate.

## Bounded evidence anchors

These short literal fragments are audit locators, not code to import or ship. Match them only inside the corresponding hashed resource; complete logic is qualified in the contracts above.

| ID / anchor | Short fragment |
| --- | --- |
| H line 746, offset 58913 | `id="audioSearchModal"` |
| H line 2510, offset 146315 | `const audioBtn = document.getElementById('btnAudioSearch');` |
| S offset 75467 | `function handleAudioSearchDrop(e){e.preventDefault()` |
| S offset 75753 | `function _setAudioSearchFile(e){const t=e.name||""` |
| S offset 76580 | `async function startAudioSearch(){const e=window.__SOUNDSEEKER_IS_SIDECAR__` |
| S offset 80549 | `async function handleAudioSearchDropPaths(e){const t=e&&e[0]` |
| A line 1748, offset 115242 | `function _dispatchDropIngest(paths, pos) {` |
| P offset 7889 | `async function loadBlobIntoPlayer(e)` |
| D offset 17546 | `function selectRow(e,t)` |
| P offset 39170 | `async function loadAndPlay(e,n)` |
| P offset 41957 | `function togglePlay(){if(S.currentFile)` |

Integrity verification is reproducible with PowerShell `Get-FileHash -Algorithm SHA256` and file lengths after sourcing the project environment; reference content inspection uses `[IO.File]::ReadAllText` plus bounded `Substring`, never execution. Original EXE, manifest, and all 26 available resource size/hash checks were repeated after writing this document and still matched the audit receipt. All 11 short anchors above were mechanically checked at their recorded UTF-16 offsets. No production tests were run because this increment is documentation-only and original native/runtime behavior is deliberately untested.

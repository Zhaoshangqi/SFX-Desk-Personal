# Drag failure reassessment — 2026-09-08

Status: **audit complete; the user's subsequent bounded native implementation assignment is applied. Native drag/DAW acceptance remains unverified. See the authorized implementation addendum at the end for the current API, changes and verification.**

Snapshot convention: all audit sections preceding the implementation addendum describe the **pre-implementation source snapshot**. Their source anchors, hashes, restrictions and “not run/not implemented” statements are historical, not assertions about the subsequently authorized patch or concurrent parent/frontend work. The implementation addendum supersedes the audit-only stop condition; it does not authorize additional work.

Parent handoff: the master plan is now present at `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-08-full-fidelity.md:13`. This bounded reassessment supplies drag-root-cause evidence for the parent's R0-to-R1 transition; it does not mark receiver acceptance complete. Finding IDs R0–R5 below are local audit IDs, not the master plan's release stages. Missing reference-backend evidence is explicitly deferred, not a reason to continue unbounded exploration.

## Original audit scope and evidence boundary

- Workspace: `E:\zhaoshangqi\AI\soundseeker-model-kit`.
- Sole deliverable written by this audit: `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-08-drag-reassessment.md`.
- Inspected current source, existing test source, installed Rust crates, supplied extracted reference resources, and official documentation. Ran in-memory source probes only: Node/jsdom with mocked backend/media and Python `-B` source assertions. jsdom is a simulated DOM library, not a controlled browser application.
- No desktop/GUI/browser control, clipboard calls, app/REAPER/original SoundSeeker launch, installation, original-index edits, or commands to write C-drive files. No source/configuration/test/build/resource files were changed. No extraction script was modified.
- Existing test suites that create artifacts, build outputs, temp files, or invoke native clipboard/desktop code were not run. The old acceptance report is historical evidence, not a fresh test result. The directory is not a Git checkout; a Git diff is unavailable.
- Confidence below separates a **confirmed code/contract defect** from proof that the defect caused the user's particular attempted gesture. Without event traces or receiver evidence, the latter cannot be asserted.

## Executive findings

The previous canonical-path repair fixes only the string passed into `SHParseDisplayName`. It cannot establish that a drag gesture reaches native code, starts while the initiating button is still held, produces a receiver-compatible data object, or finishes with an accepted drop.

| ID | Finding | Confidence and symptom coverage |
| --- | --- | --- |
| R0 | Installed-reference Ctrl-waveform gesture is not implemented by the current player. With no selection, Ctrl-drag creates a selection rather than exporting the whole file. | **High, deterministic gesture mismatch.** A direct explanation if the user follows the reference workflow; not proof about a separate ready-button drag. |
| R1 | The real programmatically created Tauri WebView retains its default native drop handler while our outgoing entry points and organizer sorting depend on HTML5 drag events. | **High, confirmed incompatible configuration/architecture.** Strong evidence for internal HTML5 drop failure; only a candidate contributor to external drag initiation. It does not prove `dragstart` never fires. |
| R2 | Native begin crosses async IPC, filesystem validation, UI-thread dispatch and Shell parsing without gesture lifetime validation or single-flight protection. | **High, confirmed missing guards; medium for the reported timing failure.** Early-release/queued-stale-start is possible. Duplicate pending requests were reproduced in a source probe. |
| R3 | `SHCreateDataObject` receives absolute PIDLs in its documented immediate-child-PIDL array, with no parent folder. | **High, documented contract violation for ordinary nested filesystem paths.** Actual construction/format/receiver failure remains unmeasured; some Shell behavior may tolerate this input. |
| R4 | `.ok()` treats `DRAGDROP_S_CANCEL` as success and the returned `DROPEFFECT` is discarded. Both IPC and frontend erase the distinction. | **High, certain outcome/diagnostic defect.** Does not itself prevent a drop; hides cancellation, rejection and some no-op outcomes. |
| R5 | Export readiness is coupled to audition-proxy completion; prepare failure has no explicit retry. A numerically unchanged edit can hide the error and leave an idle “preparing” state. | **High, source-confirmed gating; idle-state defect reproduced.** Explains a disabled drag surface on this failure path, not failure after a genuinely ready native begin. |

**Do not close this as another path-format-only repair, and do not label one configuration toggle a complete fix.**

## Pre-implementation snapshot: exact anchors

| Area | Current source reference |
| --- | --- |
| Selection identity/readiness | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:39` |
| Debounced prepare and stale-response guard | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:60` |
| Waveform pointer down/move/up | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:82` |
| Boundary edit/error clearing | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:114` |
| Native transfer/HTML5 dragstart | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:138` |
| Green drag surface, pointercancel, drag button and status | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx:155` |
| Result-row dragstart | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:509` |
| Player remount keyed to source identity | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:576` |
| Organizer internal collection sorting | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Organizer.tsx:94` |
| Playlist internal sorting/outgoing files | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Organizer.tsx:106` |
| Frontend transfer result types and IPC | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\lib\backend.ts:21` and `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\lib\backend.ts:42` |
| Actual main-window builder | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\lib.rs:74` |
| Empty configured window list | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\tauri.conf.json:14` |
| Async file/clip commands | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:78` and `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:122` |
| Owned published clip validation | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:3` |
| Drop-source state decision | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:85` |
| UTF-16 Shell-path conversion | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:120` |
| IDataObject construction and native outcome | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:153` |
| Durable clip publication | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\audio_clips.py:201` |
| Audition proxy required before prepare response | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:381` |
| Serialized worker and response timeout | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\worker.rs:207` and `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\worker.rs:227` |

### R0 — Reference gesture versus our gesture

Our waveform pointer handler checks left button and Alt, not Ctrl. A press outside the green selection follows selection creation, calls `preventDefault`, captures the pointer and sets `gesturing=true`. There is no whole-file waveform drag path when selection is absent. A release finishes selection; preparation then debounces for 300 ms; only the prepared selection surface/button offers outgoing HTML5 dragging. The result-row whole-file path is a different control.

Consequently, Ctrl-dragging a fresh waveform as instructed by SoundSeeker cannot perform the same operation here. Inside an already ready green selection, Ctrl is simply ignored; that surface still depends on HTML5 `dragstart`.

This is verified independently of Windows event delivery. The installed-reference anchors and the distinction from current website claims appear below.

### R1 — Native drop handler versus HTML5

The main window is built with `WebviewWindowBuilder::new`, not `from_config`, and no `.disable_drag_drop_handler()` is applied. `app.windows` is empty. Editing a nonexistent configured main-window entry alone would not change this actual builder path.

The installed Tauri default sets `drag_drop_handler_enabled=true`. Runtime-wry installs its file-drop handler and returns `true` from its callback. Installed Wry then attempts `ICoreWebView2Controller4::SetAllowExternalDrop(false)` and replaces child-window OLE drop targets using `RevokeDragDrop`/`RegisterDragDrop`. Its replacement consumes `IDataObject` as `CF_HDROP`; our organizer uses custom HTML5 MIME data instead. This contradicts Tauri's documented requirement to disable this WebView handler for Windows HTML5 DnD. [Tauri configuration contract](https://v2.tauri.app/reference/config/#dragdropenabled).

Important limits:

- `.drag_and_drop(false)` is a separate **window-builder** API, not the WebView handler switch. Both methods exist in the installed crate; do not substitute them by name similarity.
- `AllowExternalDrop` controls objects dropped **into** the WebView; it is not a general outgoing-drag enable bit. [Microsoft WebView2 contract](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2controller4?view=webview2-1.0.3537.50).
- The replacement-target code proves interference with destination-side HTML5 processing. It does **not** by itself prove suppression of every source-side `dragstart`. Native OLE dragging can coexist with native incoming-drop handling if initiation does not rely on the conflicting HTML5 mechanism. The installed reference uses mouse-movement initiation and explicitly distinguishes self-drag events.
- If our native operation starts late over its own WebView and supplies usable `CF_HDROP`, Wry can advertise COPY and emit a native drop event. There is no application ingest consumer in the inspected builder/frontend path. A COPY effect is therefore not proof of DAW import or even useful application delivery.

The whole-feature plan must choose how incoming OS files, outgoing OS files, waveform selection and internal organizer sorting coexist. A global switch without that decision can trade one failure for another.

### R2 — Native begin has no durable gesture boundary

Current sequence:

1. HTML5 `dragstart` calls `preventDefault`; the green-surface handler also clears the waveform's local `drag.current`.
2. `transferClip`/`transferFiles` invokes an async Tauri command; neither receives a pointer/gesture identifier, cancellation generation, deadline or in-flight identifier.
3. Clip transfer validates manifest/canonical paths and byte size. File transfer opens SQLite, resolves up to 500 IDs and checks availability.
4. `run_on_main_thread` dispatches the closure. Off the main thread this is an event-loop message, not immediate native initiation.
5. On the UI thread, the closure initializes OLE, parses all paths, creates the data object and only then enters `DoDragDrop`.
6. The response waits for the synchronous OLE loop to end, through a channel plus `spawn_blocking`. It is a **completion response**, not a “native begin accepted” acknowledgement.

Canceling HTML5 dragstart deliberately aborts the browser drag; it does not synchronously start OLE or preserve a browser drag session through the awaited IPC. It also does not physically release the mouse button, so this pattern is not necessarily broken when native begin is quick. [HTML drag-initiation algorithm](https://html.spec.whatwg.org/multipage/dnd.html#drag-and-drop-processing-model).

There is no last-moment held-button check, no stale gesture rejection, no frontend cancel command and no native single-flight guard. `QueryContinueDrag` returns DROP whenever `MK_LBUTTON` is absent; it cannot distinguish release **during an established drag** from a request that arrived after its initiating gesture already ended. A late begin can immediately finish, reject, or act on the current unintended target. The current callback logic is conventional for an already-active left-button drag; the missing invariant is valid initiation. [Microsoft QueryContinueDrag](https://learn.microsoft.com/en-us/windows/win32/api/oleidl/nf-oleidl-idropsource-querycontinuedrag).

Shell parsing remains on the main thread and in the critical begin interval; Microsoft specifically warns that `SHParseDisplayName` can stall the UI and advises background invocation. This matters particularly for many files, unavailable/network paths and Shell extensions. Merely making the command `async` does not move the inner Shell parsing off the UI thread. Any later preparation design must respect COM apartment ownership/marshalling rather than moving raw interface pointers between arbitrary threads. [Microsoft SHParseDisplayName](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shparsedisplayname).

The in-memory probe also dispatched two synthetic `dragstart` events before the first mocked transfer resolved: both invoked native transfer. This confirms absent single-flight enforcement, not an observed OS nested-drag failure.

### R3 — Correct Shell string is not a correct Shell data object

`shell_path` now preserves UTF-16 names and translates canonical drive/UNC prefixes at the Shell boundary. Keep canonical ownership/path validation intact. Do not replace it with string prefix checks or pass arbitrary frontend paths to solve drag issues.

The next call is independently problematic: `SHParseDisplayName` returns an **absolute** PIDL; the code pushes that pointer unchanged and passes the array to `SHCreateDataObject(None, ...)`. Microsoft specifies that its `apidl` entries are relative to `pidlFolder` and contain one child SHITEMID followed by a terminator. A nested filesystem absolute PIDL does not satisfy that immediate-child contract. `pidlFolder` being optional does not make the array parameter an absolute-PIDL API. Rust's generated binding erases the semantic distinction into `*const ITEMIDLIST`, so compilation does not validate it. [Microsoft SHCreateDataObject](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shcreatedataobject).

This is a confirmed API-contract defect, **not** proof that `SHCreateDataObject` returned an error on the user's Windows build. The earlier report says path parsing progressed to a clipboard error after the prefix repair; that is compatible with construction tolerating these inputs. There is no fresh `IDataObject::QueryGetData/GetData(CF_HDROP)` result. An interface pointer alone is not proof of a DAW-compatible file-list payload.

Contract choices for the parent to evaluate, not implementation instructions:

- Single file or one true parent: bind the absolute item to its parent, use the returned child PIDL with the parent's `GetUIObjectOf<IDataObject>`, or use a correctly constructed parent/child Shell-data-object path.
- `SHBindToParent` returns a borrowed child pointer into the original allocation. Retain the owning absolute PIDL until use completes; never `CoTaskMemFree` that child separately. [Microsoft SHBindToParent lifetime](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shbindtoparent).
- Arbitrary multi-parent file selections need an explicit multi-item contract, not children from different parents attached to a guessed parent. `SHCreateShellItemArrayFromIDLists` explicitly accepts absolute PIDLs, and `IShellItemArray::BindToHandler` exposes `BHID_DataObject`; its documented flat-data-object restriction must be accounted for and tested. Do not declare universal mixed-parent support from the presence of those methods alone. [Absolute item-array API](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-shcreateshellitemarrayfromidlists), [handler restrictions](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-ishellitemarray-bindtohandler).
- Whatever construction route is chosen must expose the intended original-quality persistent WAV/source files in `CF_HDROP`, not the audition proxy, and must prove correct format/medium lifetime without touching the clipboard.

Current RAII keeps full parsed PIDLs and the data object alive across `DoDragDrop`, and balances successful `OleInitialize` with uninitialization. No use-after-free or missing OLE initialization is established by this audit. The defect is the identifier contract and lack of payload validation, not evidence that those existing lifetime guards should be removed.

### R4 — Cancellation and effect information are lost

Installed `windows` returns raw `HRESULT` from `DoDragDrop`. Installed `windows-result::HRESULT::ok()` checks only whether the signed value is nonnegative. Both `DRAGDROP_S_DROP=0x00040100` and `DRAGDROP_S_CANCEL=0x00040101` pass that check.

The current native function discards `effect` and returns `Ok(())`; Rust commands return unit; TypeScript declares `Promise<void>`. The waveform shows the same “drag ended; check DAW” message for all resolved outcomes, while result/playlist drag callers only handle rejection. The wording is not an explicit claim of successful import, but it cannot tell a user that the operation was canceled or accepted nowhere.

The parent needs a result contract that distinguishes at least canceled, no accepted effect, accepted copy, pre-start rejection and native failure. Preserve the raw HRESULT and effect for diagnostics; treat a canceled effect as unspecified rather than reading it as delivery evidence. Even an accepted COPY is an OLE receiver acknowledgement, not proof that a DAW saved or reopened the imported audio. [Microsoft DoDragDrop result contract](https://learn.microsoft.com/en-us/windows/win32/api/ole2/nf-ole2-dodragdrop).

### R5 — Readiness and error recovery

The existing selection-key and effect-cleanup guards are useful and passed the current in-memory probes. Changing a selection disables the old token; an out-of-order prepare response cannot publish readiness for the new selection. A ready green-region pointerdown deliberately avoids `preventDefault`, capture and `setGesturing(true)`; the broad assertion “the waveform always cancels pointerdown” is false. Resize/Alt gestures intentionally disable readiness. Pointercancel clears the local gesture state.

Remaining failure paths:

- `DesktopService.prepare_clip` publishes the high-quality artifact first, then requires an FFmpeg 48 kHz stereo audition proxy before returning the token. If proxy generation fails, the already-published export is not returned to the UI, and the drag controls remain unavailable. The native begin itself does **not** perform the 300 ms debounce or decode; those happen earlier. Distinguish preparation latency from the native-begin race.
- A prepare rejection sets an error, but there is no retry action or explicit preparation-state machine. Re-entering a numerically equal boundary such as `2.0` after `2` clears the error while leaving `selectionKey` unchanged. The effect dependencies do not rerun. The UI then says it is preparing, despite no active request. This exact case was reproduced with a rejecting mock backend.
- Worker requests are serialized behind a mutex; the normal response timeout is 240 seconds after request submission. Queue contention and backend work can delay readiness. The effect's stale-response guard ignores results but does not cancel backend work. These are possible readiness delays, not measured causes of this attempt.

## Installed reference: provenance, actual functions, missing resource

The extractor manifest identifies source `D:\soundseeker\SoundSeeker.exe`, 80,462,848 bytes, SHA-256 `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`, and reports the source unchanged. This is **extractor provenance**, not a new execution or independent re-extraction by this audit. Manifest anchor: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\manifest.json:2`.

The extraction was being expanded during the audit. After the parent's update, the real `/index.html` was rechecked: 169,427 bytes, SHA-256 `fcbd00bf65d1d9d77e5fa589f5cf580a9e5e100c947f18847e8f13c98c7835c3`, manifest offset 61,141,066. Relevant resource hashes below matched the manifest; no reference JS was executed or copied into product code.

| Resource | SHA-256 verified against manifest |
| --- | --- |
| `/js/player.js` | `739d3e925185b3a2d8ccc5a7fd8bcc2eb685fbdb7f0c91566c1c075e41e02cac` |
| `/js/integration.js` | `09ca9076ff7827f65be94b70e43ddf61c58770a5534106b11990eedc43902b2b` |
| `/js/keyboard.js` | `ab46297bc1442e24ef232465bde886f096b4496f15d66ed0ebce6b783ee05ee1` |
| `/js/playback-engine.js` | `fe959256b7c7865667f5ec478e8936ada01f3ffd85f62dfa2463c81cd4b42c00` |
| `/app-shell.html` | `99d39f25fb4bea97c96afc0c4d41d338bf73906a45882e994eb2fefc703437bf` |

For minified JS, references use line 1 and a one-based UTF-16 character column, plus a named symbol so they remain locatable.

| Installed behavior | Exact extracted-resource reference |
| --- | --- |
| Actual player import | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html:826` |
| Actual integration and TauriConfig imports | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html:852` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html:853` |
| Waveform mouse down arms `modkey-pending`; document mousemove reaches a 4 px horizontal threshold before `_startTauriDragOut` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\player.js:1:21267` |
| `_isPrimaryDragModifier` checks Ctrl without Meta; `_startTauriDragOut` stops playback and selects export bounds | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\player.js:1:26877` (modifier immediately precedes this function) |
| Existing selection over 0.05 seconds goes through `_tauriDragSelection`; absent selection falls back to `TauriConfig.startFileDrag(file_path, file_name)`. Detected-region hit can choose region bounds, or an enclosing selection with 0.01 s tolerance. | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\player.js:1:26877` |
| `_tauriDragSelection(start,end)` delegates to `TauriConfig.startFileDrag(path,name,start,end)` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\player.js:1:27634` |
| Integration rendered-export row arms on left mousedown, crosses a 6 px Manhattan-distance threshold, removes document move/up listeners, then calls `TauriConfig.startMultiFileDrag(paths)` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\integration.js:1:18753` |
| Shell uses native incoming-drop events and relays separate self-drag/self-drop events | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\app-shell.html:1648` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\app-shell.html:1687` |

`keyboard.js` is not the waveform native-drag implementation. `playback-engine.js` is a small Tauri environment/invoke lookup helper, not the missing drag backend. The `drag.js` mention near shell line 63 concerns window drag-region/chrome handling; it is not evidence that a standalone `/js/drag.js` implements outgoing waveform files.

**Parent resource request, already communicated:** extract the exact imported URI **`/js/tauri-config.js`** with the existing audit script. It was not available at the last read during this report's initial preparation. This is needed to inspect `startFileDrag`/`startMultiFileDrag`, rendered versus source payloads, native command names, preparation/begin ordering and completion handling. Follow imports from that validated resource if necessary; do not guess resource names or take over the extraction script. Native Rust implementation details are not proved by frontend resource text.

The current public FAQ independently describes Ctrl-waveform drag on both platforms, selection versus whole-file delivery, and effects baked into exported content. This is **website documentation fetched on 2026-09-08, not a version-pinned specification for the installed executable**. The installed player confirms the modifier and selection/whole-file call routing; effect-baking and late-begin behavior still require the delegated resource/backend evidence. The website's broad “selection” statement also omits the installed player's short-selection and detected-region branches. [Official SoundSeeker FAQ](https://soundseeker.cn/guide/07-troubleshooting-support-faq/).

## Exact installed Rust API evidence

Versions are resolved from `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\Cargo.lock:3167`, not inferred from semver ranges: Tauri 2.11.5; tauri-runtime 2.11.3; tauri-runtime-wry 2.11.4; Wry 0.55.1; Tao 0.35.3; webview2-com 0.38.2; windows 0.61.3; the application's windows-core 0.61.2 / windows-result 0.3.4. Other dependency versions coexist; do not accidentally audit the 0.62/0.4 HRESULT implementation instead.

| Verified API/source fact | Installed file reference |
| --- | --- |
| `WebviewWindowBuilder::new` builds a fresh WebView builder | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-2.11.5\src\webview\webview_window.rs:101` |
| `.drag_and_drop(bool)` affects the window; `.disable_drag_drop_handler()` affects the WebView | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-2.11.5\src\webview\webview_window.rs:718` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-2.11.5\src\webview\webview_window.rs:1031` |
| `WebviewAttributes::new` enables native drop handling | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-runtime-2.11.3\src\webview.rs:515` |
| Runtime installs Wry handler and emits framework events | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-runtime-wry-2.11.4\src\lib.rs:4862` |
| Wry's WebView2 external-drop switch | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\wry-0.55.1\src\webview2\mod.rs:150` |
| Replacement OLE targets and `CF_HDROP` consumption | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\wry-0.55.1\src\webview2\drag_drop.rs:67` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\wry-0.55.1\src\webview2\drag_drop.rs:104` |
| Main-thread dispatch executes immediately only on main; otherwise enqueues | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-runtime-wry-2.11.4\src\lib.rs:235` |
| Async IPC response spawns runtime task | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\tauri-2.11.5\src\ipc\mod.rs:371` |
| `SHCreateDataObject<P3,T>(Option<*const ITEMIDLIST>, Option<&[*const ITEMIDLIST]>, P3) -> Result<T>` forwards raw pointers; does not split PIDLs | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:2591` |
| `SHParseDisplayName` output pointer binding | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:3689` |
| `SHBindToParent<T>(absolute, Option<*mut *mut ITEMIDLIST>) -> Result<T>` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:2482` |
| `IShellFolder::GetUIObjectOf<T>(HWND, &[*const ITEMIDLIST], Option<*const u32>) -> Result<T>` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:35714` |
| `SHCreateShellItemArrayFromIDLists(&[*const ITEMIDLIST]) -> Result<IShellItemArray>` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:2807` |
| `IShellItemArray::BindToHandler<P0,T>(P0, *const GUID) -> Result<T>`; `BHID_DataObject` exists | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:38435` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\UI\Shell\mod.rs:6138` |
| `IDataObject::GetData` returns `Result<STGMEDIUM>`; `QueryGetData` returns raw HRESULT | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\System\Com\mod.rs:4677` |
| `DoDragDrop(..., *mut DROPEFFECT) -> HRESULT`, not `Result<()>` | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\System\Ole\mod.rs:107` |
| Cancel/drop HRESULT constants and success conversion | `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-0.61.3\src\Windows\Win32\Foundation\mod.rs:1026` and `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f\windows-result-0.3.4\src\hresult.rs:35` |

These are source-verified signatures, not compilation/behavior verification of a proposed replacement. A future native button-state check also needs its correct feature/API contract: `GetAsyncKeyState(i32) -> i16` exists under `Win32_UI_Input_KeyboardAndMouse`, which is not explicitly selected by this application's Windows dependency. It was neither invoked nor added.

## Tests and probes: what the evidence actually proves

### Existing test-source coverage

- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.test.tsx:49` directly fires a synthetic HTML5 `dragStart` and asserts a mocked token transfer. It bypasses WebView2, real gesture recognition, IPC, OLE, all native data formats and the receiver. Its clipboard path is also mocked; none of the real clipboard paths were run here.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.test.tsx:62` checks stale-range rejection. Pointer/resize coverage begins at line 23. These do not validate the actual window builder or native start timing.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\lib\backend.test.ts:7` checks conversion to an Error instance, not distinct native outcomes or even the exact retained message.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:137` checks path-string conversion only. `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\tests\clip_transfer.rs:7` is an explicitly ignored clipboard test, not drag acceptance; it was not executed. The same file's other tests cover manifest/path/size ownership and junction rejection, not PIDL shape or `CF_HDROP`.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_audio_clips.py:66` and `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_preview_identity.py:36` validate publication/sample or audition boundaries, not outgoing Windows file delivery. Their file-generating suites were not rerun under this document-only write scope.
- `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-08-core-workflows.md:19` already marks receiver acceptance incomplete. Its lines 38–40 describe the historical parse repair and denied clipboard access. That clipboard denial is **not** evidence that `DoDragDrop` needs clipboard access or must fail for the same reason.

### Fresh, write-free source probes

Executed from the desktop directory with `node --input-type=module`, script supplied on stdin. Used installed `rolldown/utils.transformSync` with `tsconfig:false`, no sourcemap/output files, to transpile the current `WaveformPlayer.tsx` in memory. React and Testing Library rendered it into jsdom; backend calls were mocks, audio pause was stubbed, asset URLs were absent, and no native APIs were loaded. Execution exited 0 in approximately 3.84 seconds.

Seven assertion groups completed:

1. Pending selection cannot transfer; ready-region pointerdown does not cancel/capture or disable dragging.
2. Dragstart cancels the DOM event and invokes the prepared token with `clipboard=false`.
3. Resize makes transfer unavailable; pointercancel restores readiness.
4. Two synthetic dragstarts dispatch two transfer requests while the first is unresolved — **confirmed defect**, not desired acceptance behavior.
5. Changed range rejects the previous token; delayed preparation does not automatically start an old/released gesture.
6. Rejected preparation plus numerically equivalent boundary edit clears the error, does not retry, and displays idle “preparing” — **confirmed defect**.
7. A superseded preparation resolving before the newest one cannot make the current selection ready; only the new token transfers.

Additionally, stdin-only `python -B -` completed six source assertions: actual default-handler builder, installed Wry external-drop replacement, absolute PIDLs forwarded to the child-array API, no begin/session guard in commands/native code, lossy HRESULT conversion, and proxy completion preceding the returned clip token. Parsed installed HRESULT constants confirm both DROP and CANCEL convert to Rust success. These are **source checks that detect current defects**, not native runtime tests or a six-test acceptance suite.

### Proposed regression matrix — for the parent plan, not executed/implemented here

| Test | Desktop-free strategy and required assertion |
| --- | --- |
| Gesture parity | Component/state-machine tests for bare selection, ready-selection export, Ctrl whole-file export, Alt move, edge resize, Ctrl click versus threshold drag, and no export on a click. Freeze the parent's chosen product contract first. |
| Actual window policy | Assert policy used by the real Rust main builder, not only JSON. Cover native inbound files and internal organizer sorting together. A config/source test cannot prove actual WebView2 event delivery. |
| Delayed begin | Fake native dispatcher and input-state provider: release/cancel/blur/selection replacement before dequeue or before OLE entry must reject the original gesture. Also test release then re-press: held button alone must not revive the stale gesture. |
| Single-flight | Deferred promises plus native guard unit tests: repeated begins start at most one operation; guard clears on every success/error/cancel path. No OS drag loop needed. |
| Preparation state | Fake timers/deferred prepare: debounce, out-of-order replies, changed identity, exact-key retry after failure, numerically equivalent edit, and missing preview proxy. No endless busy message without outstanding work. |
| Export versus audition readiness | Inject proxy failure after successful artifact publication; assert the explicitly approved export/preview availability policy and stable token lifecycle. Do not silently fall back to an unprocessed source or audition proxy. |
| Pointer cleanup | Exercise pointerup, pointercancel, lost capture and blur without browser/desktop control; ensure local selection state and queued native-begin state are independently invalidated as specified. |
| Drop-source decisions | Invoke pure decision logic with synthetic Escape/left-button/modifier states. Continue while held, cancel on Escape, finish only for a valid established gesture. Mock input providers; no key polling of the desktop. |
| Outcome mapping | Fake HRESULT/effect pairs: CANCEL with unspecified effect, DROP/NONE, DROP/COPY, negative HRESULT and unexpected nonnegative status. Preserve distinct IPC/UI outcomes; no “imported into DAW” assertion from unit success. |
| Shell PIDL and file-list payload | Under separately authorized E-drive fixtures, use a non-GUI Windows test process with explicit OLE initialization. Construct the data object and call `QueryGetData`/`GetData(CF_HDROP)`, decode returned paths in-process and release STGMEDIUM correctly. Never call `DoDragDrop`, `OleSetClipboard`, `OleGetClipboard`, `OpenClipboard`, UI automation or a DAW. Test Unicode/spaces, multiple files, mixed parents, prefix conversion, lifetime and exact persistent export paths. This requires fixture writes, so is proposed only here. |
| Ownership and publication | Retain UUID/manifest/junction/size checks and source immutability. Later file fixtures must stay on E with temp/cache paths pinned there. UNC/long-path behavior needs authorized actual fixtures or explicit unsupported status, not just prefix-string assertions. |
| Diagnostics | Inject stage outcomes: prepare requested/ready/error, gesture armed/canceled, native queued/entered, PIDL/data-format failure, final HRESULT/effect. Assert correlation IDs and privacy-safe records; no clipboard instrumentation. |

Even a desktop-free in-process Shell-data-object test does not prove WebView2 trusted-event delivery, cross-process DAW acceptance, project persistence or audio correctness after receiver import. Those remain a separate, explicitly authorized manual/runtime gate; they are not prerequisites to finishing this audit or the parent's plan.

## Parent decisions and handoff

Before implementation, finalize the entire workflow: modifier and whole-file/selection semantics; source versus processed export and effect baking; durable artifact/preview readiness; incoming/self/internal/outgoing DnD coexistence; gesture ownership across async begin; Shell data-object construction and format verification; outcome model, cancellation and retry; and a desktop-free regression tier distinct from receiver acceptance.

Do not import reference implementation code/resources into the product. Use the validated extraction as behavioral evidence. The next precise missing evidence is `/js/tauri-config.js`, not an assumed `/js/drag.js`. The public website is supplementary and must remain version-distinguished from the installed EXE.

Audited source SHA-256 anchors, captured after the probes:

| Source | SHA-256 |
| --- | --- |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\WaveformPlayer.tsx` | `9be7f6731fe6d5ddddd8a15a404ba2a081a4a3f450a7c48befce4da100bbb749` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs` | `de1c7b2a850bab5ae2bab83064663f0d648ef910c4d291095f8e72e836199c1e` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs` | `cde3b1e525465acf84913a4deb04a45783a03d4d2a550fc451ffc13b2e2c1d79` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\lib.rs` | `c91374d54184596ce1c69cefd7fe4a71ec3ed57ab2b4efe1f517bbbd8961e204` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\Cargo.lock` | `0df753efdd8477563593cacda310c69e1cff8b43027e2d8c7390d221c8c66a6d` |

Conclusion: **source-level blockers, contract defects and missing diagnostics are established; the user's exact failed drag and actual DAW receipt are not reproduced.** The master plan now exists. This audit stops here; keep the receiver-delivery gate open and wait for the parent's narrowly bounded implementation scope.

## Authorized native implementation — 2026-09-08

### Scope and handoff contract

The subsequent user assignment explicitly approves implementation after the parent authored the whole-feature plan and fidelity addendum. This patch owns only the three named Rust source files, existing Windows dependency feature flags in Cargo.toml, and this report. Frontend/API consumers, waveform gestures, preparation/readiness and layout remain parent-owned. No extracted reference code was imported, and no extraction script, original index or frontend file was edited by this assignment.

Both `transfer_files` and `transfer_clip` now return `Result<TransferOutcome, PublicError>` with the **same input arguments as before**. Successful IPC resolution is exactly a JSON object with two fields, `status` and `effect`; status uses snake-case strings and effect is a numeric Windows effect bitmask (`u32` in Rust).

| Returned object | Meaning |
| --- | --- |
| `{"status":"dropped","effect":1}` | OLE completion reports an accepted COPY effect. The implementation retains the returned effect bits; COPY is the only effect offered. This is not proof of a DAW importing or saving media. |
| `{"status":"cancelled","effect":0}` | OLE reports cancellation, or no offered COPY effect was accepted. `DRAGDROP_S_DROP` with NONE is not success; CANCEL wins even if an effect value is present. |
| `{"status":"copied","effect":1}` | The existing clipboard branch successfully completes both set and flush. This branch was not executed during verification. |
| `{"status":"not_started","effect":0}` | Another native transfer already owns the reservation, or the initiating left button is no longer held before native begin. No OS drag loop is entered on the released-button paths. |

Validation, preparation, dispatch, OLE initialization and negative native HRESULT failures remain rejected `PublicError` results, not invented cancellation/success. Unexpected positive HRESULTs with an accepted COPY effect are also errors; DROP or S_OK plus COPY is classified as dropped. Parent TS consumers must read the result rather than equating a resolved promise with delivery. The early contract handoff was sent before final validation.

### Applied native changes and current anchors

| Change | Current implementation reference |
| --- | --- |
| Disable Tauri's native drop handler on the **actual programmatically built main WebView**, not just JSON. This removes the documented HTML5/native-handler policy incompatibility. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\lib.rs:75`; desktop-free builder guard at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\lib.rs:102` |
| Serializable four-state result; process-wide atomic single-flight reservation with RAII release. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:6`; reservation at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:30` |
| Reserve **before filesystem/database work and main-thread queueing**; move the reservation into the queued operation so rejected dispatch, validation error, cancellation, completion and unwind release it. Competing file/clip/copy requests resolve not_started without entering native transfer. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:79`; clip command at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:130` |
| Replace the absolute-PIDL-as-child construction with a source-only `IDataObject` advertising Unicode `CF_HDROP` / `TYMED_HGLOBAL`. A DROPFILES header precedes fully qualified UTF-16 paths, each NUL-terminated, followed by the extra list terminator. Mixed parents/drives/UNC names do not need a shared Shell parent. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:328`; format enumeration at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:303` |
| Every GetData allocates its own movable HGLOBAL and copies the owned payload. `pUnkForRelease=None` transfers that medium's release responsibility to the recipient. Releasing one medium or dropping the IDataObject does not invalidate another returned medium. Allocation/lock failure does not leak an allocated handle. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:238`; canonical-format contract at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:273` |
| Preserve HRESULT and effect separately; check physical left-button state before payload preparation and again before invoking the DoDragDrop closure. Input-state provider, preparation and native entry are injectable for tests. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:356`; begin boundary at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:378`; OS wiring at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:393` |
| Preserve ID-to-database path lookup, file existence/deduplication and clip UUID/manifest/canonical-parent/size checks. No frontend arbitrary-path input was introduced. Payload construction additionally rejects empty/over-500 lists, relative paths, embedded NULs, overlong path strings and unsupported prefix conversion that becomes relative. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:79`; owned clip validation at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:47` |
| Explicitly enable `Win32_Graphics_Gdi`, `Win32_System_Com_StructuredStorage`, `Win32_System_Memory` and `Win32_UI_Input_KeyboardAndMouse` on the existing windows 0.61 dependency. No new package was installed. | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\Cargo.toml:38` |

The direct file-list object follows Microsoft's [CF_HDROP contract](https://learn.microsoft.com/en-us/windows/win32/shell/clipboard#cf_hdrop) and [IDataObject::GetData medium-ownership contract](https://learn.microsoft.com/en-us/windows/win32/api/objidl/nf-objidl-idataobject-getdata). The implementation was compiled against the installed windows 0.61.3 APIs, not signatures inferred from another crate version. It does not synthesize CIDA/Shell-item formats or claim every DAW accepts CF_HDROP alone.

### TDD and non-GUI verification

All commands sourced `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\dev-env.ps1` first; offline/locked Cargo execution and E-drive toolchain/cache/temp/target paths were retained. No app, REAPER, original SoundSeeker, browser or desktop control was launched. No clipboard API or DoDragDrop was invoked by a test, and no desktop input state was polled by a test. In-memory native tests use fake absolute names, not UNC/network or long-path filesystem access.

1. **RED before implementation:** five new source/wiring regression tests ran and failed assertions against the old builder, child-PIDL construction, erased outcome, missing held-button check and missing pre-queue reservation. This was a real five-test failure, not merely a compilation failure.
2. **GREEN targeted:** `cargo test --offline --locked --manifest-path desktop/src-tauri/Cargo.toml --lib drag_ -- --nocapture` passed **14/14**. Behavioral cases cover exact JSON serialization; competing and cross-thread reservations plus error/unwind/dropped-closure release; HRESULT/effect mapping; release before/during preparation; exactly-once fake native entry; preparation/native error propagation; and IDataObject format/payload/lifetime contracts. The intentional caught panic exercises guard cleanup and is not a failed test.
3. **Full Rust suite:** `cargo test --offline --locked --manifest-path desktop/src-tauri/Cargo.toml -- --skip native_clipboard_accepts_canonical_paths` exited 0: **48 passed, 0 failed, 2 ignored fixture tests, 1 explicitly filtered clipboard test**. Breakdown: library 19; app_state 6; clip_transfer 3; database_migration 1; library_scan 2; portable_paths 5; soundseeker_index 8; standalone_contract 2; worker_tree 2. Existing ownership/junction checks passed with isolated E-drive fixtures. MSVC emitted an informational import-library creation message surfaced as a linker warning; this was not a warning-free test log.
4. **Clippy:** `cargo clippy --offline --locked --manifest-path desktop/src-tauri/Cargo.toml --all-targets -- -D warnings` exited 0. Its first run found one redundant immediately invoked closure in the new guard test; that test now uses a scoped block, and the rerun passed without a lint suppression.
5. **Formatting and dependency boundary:** `rustfmt --check --edition 2024 --config skip_children=true` passed for the three owned Rust files. Cargo.lock SHA-256 remains `0df753efdd8477563593cacda310c69e1cff8b43027e2d8c7390d221c8c66a6d`, matching the pre-implementation audit snapshot. No lockfile change, install or C-drive write command was performed.

Final bounded recheck after the parent's frontend integration update: repeated the same owned-file rustfmt check, full offline/locked Rust test command with the explicit clipboard exclusion, and all-targets Clippy with `-D warnings`. All exited 0: **48 passed, 0 failed, 2 ignored, 1 clipboard test filtered**; the same informational linker warning remains in the test log. No additional native implementation or frontend edits were needed. The four-state return contract above is unchanged. Parent reports that Waveform/App/Organizer consume all four outcomes and guard duplicates; that frontend integration and the Ctrl-vertical correction were not independently re-audited in this native-only recheck.

Key behavioral-test anchors: exact serde contract at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:496`; guard cleanup at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:512`; mixed-parent/Unicode/UNC/long-string GetData round-trip and independent-medium lifetime at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:653`; rejected payloads at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:711`; format negotiation/enumeration at `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\file_transfer.rs:725`. These tests construct/query/release memory only; even the lifetime test never touches the clipboard.

### Remaining boundaries for the parent

- R1/R3/R4 native defects are addressed in this source patch; R2 gains physical-button checks and native single-flight protection. **Pre-start release/fresh-press race: UNKNOWN / manually unverified.** A physical-button snapshot is not a gesture-generation token, so a stale queued request could observe a later press. This is a source-level possibility, not a reproduced runtime failure or a proven fix. Parent duplicate guards do not by themselves prove gesture freshness. No trusted-input/manual validation was performed; any such acceptance check requires separate explicit authorization. No full async-race-elimination claim is made.
- R0 gesture parity, R5 readiness/retry, TS result consumption, pointer cleanup, layout and the coexistence of incoming/internal/outgoing drops remain parent-owned. Disabling the native drop handler also changes the inbound native-event policy; the whole-feature implementation must not silently retain expectations of those native events.
- Tests verify native construction and decision contracts, not trusted WebView2 event delivery, actual long-path/UNC receiver reads, cross-process CF_HDROP acceptance, audio import/effect fidelity or DAW project persistence. Those acceptance gates stay open and require separate explicit authorization; no desktop or clipboard runtime workaround was used.
- `/js/tauri-config.js` remains the specifically identified missing installed-reference backend resource. It is not needed to complete this bounded native patch; no additional extraction or unbounded reference exploration was undertaken.

Native implementation handoff: **bounded patch applied and desktop-free Rust behavior verified; no claim that the user's real drag failure is end-to-end resolved.** Parent retains the whole-feature plan and final acceptance decision.

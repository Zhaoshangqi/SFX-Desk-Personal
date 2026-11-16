# External reference ingress: read-only Windows native architecture audit

Implementation decision after this audit: this native-path alternative is not selected for the current increment because its known Wry/Tauri message coexistence conflict has no permitted runtime acceptance evidence. The plan uses bounded DOM File bytes through the existing worker RPC instead; no COM bridge or IPC-global patch is being shipped. The candidate contract described below records the audited alternative, not user approval or the final selected transport.

Date: 2026-09-08. Project: `E:\zhaoshangqi\AI\soundseeker-model-kit`.

## 1. Decision and evidence boundary

**API-feasible, not implemented or runtime-accepted.** The installed Tauri/Wry/WebView2 bindings expose a DOM `File` to native absolute-path route independent of registering an OLE drop target:

`reference-zone HTML drop -> original File -> chrome.webview.postMessageWithAdditionalObjects(message, [file]) -> an additional WebMessageReceived listener -> args.cast::<ICoreWebView2WebMessageReceivedEventArgs2>() -> AdditionalObjects() -> GetValueAtIndex(0) -> cast::<ICoreWebView2File>() -> Path(out PWSTR)`.

Microsoft explicitly documents the DOM/native mapping and absolute-path getter. This is not Electron's nonstandard `File.path`, an input's fake path, or a filename-to-path guess. The call has **two arguments**; `[file]` is the second argument. [Microsoft JavaScript API](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/javascript/webview#postmessagewithadditionalobjectsmessage-additionalobjects), [Microsoft File API](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2file?view=webview2-1.0.4022.49).

Frozen direction after the user's bounded-status clarification: retain default WebView2 HTML drop handling and add a native **path resolver only**. An original File is attached to a bounded request; the same WebView receives a JSON response correlated by UUID, containing the path obtained exclusively from `ICoreWebView2File`. Use only a dedicated reference modal/dropzone. No global ingestion, filesystem I/O or model/job start in the COM callback. Unsupported capability returns an explicit error and offers the existing chooser; binary staging is not selected. Do not enable Tauri's native drag handler, replace Wry's IPC handler, patch browser IPC globals, or add a competing `IDropTarget`.

Sections 6.2-6.4 retain alternative stronger native-ticket/job-ownership considerations for review, not requirements to broaden this resolver-only increment. The keep-path-native/consume alternative in section 6.3 and staging comparison in section 7 are **not the frozen implementation contract**.

### Frozen resolver contract

- Request: a reserved-namespace bounded string envelope with version, UUID request ID, current document nonce/epoch and declared count 1; attach exactly one original File as the second API argument. No JS-supplied path is accepted.
- Validate native event Source and current core Source against the exact allowlist, plus the captured WebView identity, nonce, replay state and lifetime. Production default is `http://tauri.localhost`; admit `http://127.0.0.1:5177` only in the corresponding development build. Compare parsed URL components and explicit document paths, not string prefixes.
- Result: `PostWebMessageAsJson` on the same live core, using `serde_json` serialization, for example `{ version: 1, requestId, navigationEpoch, ok: true, path }` or a typed capability/validation error. Recheck source/epoch before sending; frontend accepts only a currently pending UUID in its live modal lifetime. No broadcast or script interpolation.
- Callback performs bounded COM extraction, string/schema checks and reply only. No stat/open/copy/hash/worker/model/chooser launch. The path is native-supplied but its existence, byte size and immutability are not established by resolving it. Any File.size limit is only an early advisory check until later filesystem validation outside the callback.
- Exactly one File, control-envelope/path/count limits and bounded outstanding/replay entries apply. Unavailable API returns a capability error; the UI may offer chooser on an explicit user action. No invented File.path and no binary fallback in this increment.
- The reply is **not** a reusable authorization token. If it is later passed through a path-based worker command, that command still needs its existing validation; JS receiving an authentic path does not make every later JS path trustworthy. Same-origin navigation races are not transactionally eliminated by checking Source before an asynchronous post: nonce/epoch/correlation mitigate stale handling, but same-origin XSS remains outside this guarantee.
- Wry request-format coexistence remains a required validation gate: the string candidate avoids Wry's non-string HRESULT failure but causes Tauri's known parser console error; object-valued requests require multicast runtime proof. A JSON **reply** is not the same thing as an object-valued inbound request.

**Important unresolved integration gate:** Wry already listens to every top-level web message. Object-valued messages cause its string extractor to return an error; string-valued custom messages instead reach Tauri's invoke parser and cause a console error. Section 4 describes this verified source behavior. Neither variant is certified as silent, regression-free production integration by this audit.

The full R0-R9 / 57-feature goal remains active. The existing plan has R2 in progress and R3-R9 pending. This document does not change any stage or physical-interaction acceptance row.

### Scope of work actually performed

- Read project source, manifests, lockfile, cached crate source/archive data, and official Microsoft documentation through the web tool, not a GUI browser.
- No application, WebView, browser, window, DAW, clipboard operation, OLE operation, test binary, build, package, install, or dependency update was launched.
- All PowerShell command batches sourced `scripts/dev-env.ps1` before audit tools. Explicit TEMP/TMP and audit-log paths were on E:. Subsequent batches used `.cache\temp` and `.cache\reference-ingress-native-audit.log`; the initial batch declared E-only `.audit-temp` paths before sourcing, and dev-env replaced TEMP/TMP with `.cache\temp`.
- The log variable designates an E-only path; no separate log file was written. Dev-env itself performs idempotent `New-Item -Force` on its E-only environment directories. No C-drive write command, auth repair, escalation, or configuration change was performed. No filesystem-wide write telemetry was collected.
- The mandatory team-memory query failed on sandboxed auth access. No elevated auth retry was made under this task's stricter no-C-write boundary. Prior local memory supplied only the isolated/read-only project boundary; all API conclusions below use current source or official documentation.
- Only this document is an intentional file addition. This checkout is not a Git repository according to `git status`/`git rev-parse`; consequently no Git diff or commit identity is asserted.

## 2. Installed dependency and configuration evidence

### 2.1 Exact versions and offline availability

Crate source root: `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\src\index.crates.io-1949cf8c6b5b557f`.

Archive root: `E:\zhaoshangqi\AI\soundseeker-model-kit\.toolchains\cargo\registry\cache\index.crates.io-1949cf8c6b5b557f`.

| Crate | Locked and present | Implication |
|---|---|---|
| tauri | 2.11.5 | Main-thread `WebviewWindow::with_webview` and `PlatformWebview::controller/environment` available. |
| tauri-runtime / tauri-runtime-wry | 2.11.3 / 2.11.4 | Drag-handler configuration passes through to Wry conditionally. |
| wry | 0.55.1 | Both the default IPC listener and conditional drop-target interception were inspected. |
| webview2-com / webview2-com-sys | 0.38.2 / 0.38.2 | Required COM interfaces, callback wrapper and loader libraries already installed transitively. |
| webview2-com-macros | 0.8.1 | Generates the callback `create` helper and COM `Invoke` implementation. |
| windows / windows-core | 0.61.3 / 0.61.2 | Matches the project's existing Windows dependencies and the WebView2 wrapper's 0.61 ABI types. |
| windows-core | 0.62.2 also present | Separate dependency elsewhere; do not import its `Interface`, `IUnknown`, errors or pointers into this 0.61 bridge. |
| windows-implement / windows-interface | 0.60.2 / 0.59.3 | Present wrapper dependencies; no new hand-authored COM macro package is needed. |
| uuid | 1.26.0 | Project already enables v4 UUID generation; no new random-token library is needed. |

All **13 listed package archives** were present and their SHA-256 values matched `Cargo.lock`. All **17 selected inspected source files** compared byte-for-byte with their corresponding verified archives, without extracting files to disk. Cached sparse-index entries for the WebView2 and Windows packages were present. The sys crate contains all nine loader assets for x64/x86/arm64; x64 `WebView2LoaderStatic.lib` is 10,500,016 bytes. Its inspected `build.rs` copies bundled loader files to `OUT_DIR` and emits link flags; it contains no SDK download step.

The app does not currently declare `webview2-com` directly. A future implementation should add only this Windows-target dependency, pinned to the audited version:

```toml
[target.'cfg(windows)'.dependencies]
webview2-com = "=0.38.2"
```

This belongs in the existing target table, not a duplicate table. It changes the root dependency edge and can require a lockfile update even though the package is already locked. **No manifest/lockfile was changed and no offline resolution/compile was performed.** Source/archive availability is strong evidence for offline reuse, not a claim that a modified manifest passes `cargo check --offline`. A later authorized build must remain on the current lock graph, inspect any lock delta, and refuse fetching/upgrading. Tauri itself warns that platform binding dependencies can change in minor releases; do not combine this bridge with an unrelated Tauri upgrade.

No direct dependency on `wry`, `webview2-com-sys`, a new Windows crate version, a NuGet SDK, or a browser automation package is needed for this route. Tauri already reexports `Url` for parsed origin checks. `with_webview` is behind the already-used `wry` feature, not Tauri's `unstable` feature.

### 2.2 Existing app and drag behavior

Project source references in this document are relative to the absolute project root above; cached-crate references are relative to the absolute crate source root above.

| Evidence | Current behavior / effect |
|---|---|
| `desktop/src-tauri/src/lib.rs:75` | Programmatic `main` builder calls `.disable_drag_drop_handler()` before `.build()`. Retain this exactly. |
| `desktop/src-tauri/src/lib.rs:104` | Existing structural regression test requires the disabled handler. It was read, not run here. |
| `tauri-runtime-wry-2.11.4/src/lib.rs:4862` | Installs the Wry drag handler only when `drag_drop_handler_enabled` is true. |
| `wry-0.55.1/src/webview2/mod.rs:150` | Only the enabled-handler branch sets `ICoreWebView2Controller4::SetAllowExternalDrop(false)` and constructs `DragDropController`. |
| `wry-0.55.1/src/webview2/drag_drop.rs:69` | Intercepting controller uses `RevokeDragDrop` / `RegisterDragDrop`. Do not enter or reproduce this branch. |
| `desktop/src/Organizer.tsx:116` | Internal HTML sorting uses `application/x-sfx-collection`; playlist sorting uses `application/x-sfx-playlist-item` at line 128. |
| `desktop/src-tauri/src/file_transfer.rs:415` | Existing outbound path initializes OLE and calls `DoDragDrop` or clipboard APIs. Ingress must neither call nor replace these operations. |
| `desktop/src-tauri/tauri.conf.json:1` | `app.windows` is empty; real window configuration lives in Rust. CSP is currently null. Asset protocol is enabled with an initially empty scope. |
| `desktop/src-tauri/capabilities/default.json:1` | Capability targets `main`, with `core:default` and `dialog:allow-open`. This does not authorize or validate a raw COM listener. |

An extra `add_WebMessageReceived` listener does not itself register a drop target or require changing `AllowExternalDrop`. No `dragDropEnabled: true`, `DragAcceptFiles`, `WM_DROPFILES`, window subclass, COM/OLE initialization change, clipboard inspection or `AddHostObjectToScript` is needed. Do not toggle settings in response to transient drops.

No asset-scope expansion is needed to obtain a path or prepare a reference. The current app grants preview-cache and library scopes elsewhere; adding arbitrary dropped parent directories would unnecessarily broaden access. Reference audition, if separately implemented, should use an owned approved preview rather than make arbitrary source paths globally asset-readable.

## 3. Concrete native API surface

These are installed Rust signatures or faithful expansions of installed callback macros, **not compiled bridge code**. `WinResult<T>` below abbreviates `windows_core::Result<T>` from version 0.61.2. The COM methods are unsafe even where omitted from explanatory prose.

### 3.1 Attachment on the existing main WebView

```rust
WebviewWindow::with_webview<F: FnOnce(tauri::webview::PlatformWebview) + Send + 'static>(
    &self,
    callback: F,
) -> tauri::Result<()>
```

`PlatformWebview::controller(&self) -> ICoreWebView2Controller`; `environment(&self) -> ICoreWebView2Environment`. Call `unsafe { platform.controller().CoreWebView2() } -> WinResult<ICoreWebView2>` inside that closure. The closure executes on the main thread. Its returned `tauri::Result<()>` is not an asynchronous acknowledgement that COM listener registration and the frontend handshake succeeded; publish those results separately.

Imports are available from:

```rust
use webview2_com::Microsoft::Web::WebView2::Win32::{
    ICoreWebView2, ICoreWebView2File, ICoreWebView2WebMessageReceivedEventArgs,
    ICoreWebView2WebMessageReceivedEventArgs2,
};
use webview2_com::WebMessageReceivedEventHandler;
use windows_core::{Interface, PWSTR};
```

The macro expands `WebMessageReceivedEventHandler::create` to accept:

```rust
Box<dyn FnMut(
    Option<ICoreWebView2>,
    Option<ICoreWebView2WebMessageReceivedEventArgs>,
) -> windows_core::Result<()>>
```

It returns `ICoreWebView2WebMessageReceivedEventHandler`, not a handler-registration guard. The callback options own cloned COM references; explicitly handle `None`, do not unwrap. The closure is not declared `Send`; create it on the WebView STA rather than manufacturing COM objects on a worker thread.

### 3.2 Methods and exact projection details

| Receiver | Installed method/result | Source anchor |
|---|---|---|
| `ICoreWebView2` | `unsafe add_WebMessageReceived<P0>(&self, handler: P0, token: *mut i64) -> WinResult<()>`, with `P0: Param<ICoreWebView2WebMessageReceivedEventHandler>` | sys `src/bindings.rs:1429` |
| `ICoreWebView2` | `unsafe remove_WebMessageReceived(&self, token: i64) -> WinResult<()>` | sys `src/bindings.rs:1446` |
| Base event args | `unsafe Source(&self, uri: *mut PWSTR) -> WinResult<()>` | sys `src/bindings.rs:37263` |
| Base event args | `unsafe WebMessageAsJson(&self, message: *mut PWSTR) -> WinResult<()>` | sys `src/bindings.rs:37272` |
| Base event args | `unsafe TryGetWebMessageAsString(&self, message: *mut PWSTR) -> WinResult<()>` | sys `src/bindings.rs:37284` |
| Base event args | `cast::<ICoreWebView2WebMessageReceivedEventArgs2>()` via the 0.61 `Interface` trait | sys `src/bindings.rs:37389` |
| Args2 | `unsafe AdditionalObjects(&self) -> WinResult<ICoreWebView2ObjectCollectionView>` | sys `src/bindings.rs:37405` |
| Collection view | `unsafe Count(&self, count: *mut u32) -> WinResult<()>` | sys `src/bindings.rs:25900` |
| Collection view | `unsafe GetValueAtIndex(&self, index: u32) -> WinResult<IUnknown>` | sys `src/bindings.rs:25909` |
| Returned unknown | `cast::<ICoreWebView2File>()` | 0.61 `Interface` trait |
| File | `unsafe Path(&self, value: *mut PWSTR) -> WinResult<()>` | sys `src/bindings.rs:17578` |
| Environment | `unsafe BrowserVersionString(&self, value: *mut PWSTR) -> WinResult<()>` | sys `src/bindings.rs:14044` |
| WebView/settings | `unsafe Settings() -> WinResult<ICoreWebView2Settings>`; `unsafe IsWebMessageEnabled(&self, value: *mut windows_core::BOOL) -> WinResult<()>` | sys lines 1022 / 34907 |

Here “sys” means `webview2-com-sys-0.38.2`. The token in this installed Rust projection is an **i64**, not a guessed struct with a `.value` member. The args2 getter returns a collection result directly; do not copy the C++ out-parameter spelling into Rust. The collection getter returns `IUnknown`, not a Rust `Option`; handle null/failed conversion as invalid input without panicking. Microsoft allows null entries in the underlying collection. [Microsoft args2 reference](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2webmessagereceivedeventargs2?view=webview2-1.0.3595.46).

### 3.3 Strings and ownership

`Source`, JSON/string message getters, `Path`, and version getters return COM-allocated PWSTRs. Free them exactly once with `CoTaskMemFree`, including error exits where a non-null pointer was returned. `webview2_com::CoTaskMemPWSTR` provides ownership cleanup; `take_pwstr(PWSTR) -> String` also frees its input.

**Do not use `take_pwstr` blindly for path identity:** its installed implementation uses `String::from_utf16_lossy` (`webview2-com-0.38.2/src/pwstr.rs:117`). A strict bridge must length-bound the UTF-16 read and either preserve Windows `OsString` code units or reject ill-formed UTF-16 before converting to the existing Unicode JSON worker protocol. Never silently replace code units in an absolute path. Cap paths at 32,767 UTF-16 code units and reject null/empty strings.

Extract bounded owned data on the STA and release args/collection/file references there. Send only an owned validated path/metadata record and ticket to background work. No source opening, hashing, decode, model request, file copy, blocking wait, nested event pump, or modal interaction belongs in the event callback. [Microsoft threading model](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/threading-model).

## 4. Coexistence with Wry/Tauri IPC: must not be glossed over

`wry-0.55.1/src/webview2/mod.rs:877` unconditionally attaches its IPC listener. It reads args `Source`, calls `TryGetWebMessageAsString` using `?`, and forwards the string to its IPC callback. It has no additional-objects discrimination.

| Message form | Verified installed-source behavior | Audit disposition |
|---|---|---|
| `postMessageWithAdditionalObjects({ kind: ..., ... }, [file])` | Wry's `TryGetWebMessageAsString` fails with `E_INVALIDARG` for a non-string. Its callback returns that error before Tauri parsing. | Officially valid WebView2 use, but this audit did not establish how this runtime dispatches later listeners after another listener's failed HRESULT. Do not assume object payloads bypass Wry harmlessly. |
| `postMessageWithAdditionalObjects("sfx.reference-ingress.v1:" + JSON.stringify(envelope), [file])` | Wry obtains a string and returns success after forwarding. Tauri's `Message` parser rejects the reserved prefix and schedules `console.error(...)`. | More source-predictable coexistence candidate, but knowingly not silent. Use this only as a bounded validation candidate; regression/logging effects remain to be tested. |
| JSON-string envelope without the prefix | Unless shaped as a full Tauri invoke, it fails missing required fields and also logs. | No advantage for this bridge. |
| Impersonating a Tauri invoke / extracting its invoke key / replacing `window.ipc` | Couples to Tauri internals and risks changing ordinary and fallback IPC. | Reject. |

The distinction between string and JSON-object getters is official API behavior. [Microsoft base event-args reference](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2webmessagereceivedeventargs?view=webview2-1.0.3967.48).

Tauri evidence: `tauri-2.11.5/src/ipc/protocol.rs:236` requires `cmd`, callbacks, payload and invoke key; parsing occurs at line 294; failure calls `webview.eval(console.error(...))` at line 424. Normal Tauri IPC can use its custom protocol, but `scripts/ipc-protocol.js:59` explicitly falls back to Wry postMessage. Therefore “Tauri uses fetch so web messages are unused” is false.

Do not remove Wry's listener/token, replace its IPC handler or suppress console errors globally. The new listener should ignore unrelated messages and return `Ok(())` for handled invalid bridge input after a bounded internal error classification, rather than throwing through COM or disrupting other consumers.

**Decision gate:** validate two-listener delivery and regular/fallback Tauri invokes on an authorized isolated WebView later. Prefer the namespaced-string candidate if tolerating the known bounded console diagnostic; if clean console behavior is required, the object variant needs explicit runtime proof first. If neither meets the acceptance criteria, leave drag-in unavailable and retain the chooser while designing a separately approved IPC integration. A source audit cannot certify an error-free multicast interaction that it did not execute.

## 5. Runtime capability, document identity and readiness

### 5.1 Capability detection

The File/AdditionalObjects feature is stable in SDK **1.0.1774.30**, whose documented compatible runtime is **113.0.1774.30 or later**. Do not confuse this SDK number with a browser version, or require the later host-to-page `ICoreWebView2_23::PostWebMessageAsJsonWithAdditionalObjects` API: that is the reverse direction and is unnecessary here. [Microsoft release note](https://learn.microsoft.com/en-us/microsoft-edge/webview2/release-notes/sdk/1-0-1774-30).

Proposed detection sequence, not executed:

1. Attach successfully to the existing `main` WebView; record the runtime from its actual `environment().BrowserVersionString`. A registry directory or installed crate version does not identify the running environment.
2. Check `IsWebMessageEnabled` without changing it. If disabled, fail the bridge closed; do not silently mutate settings that also affect Tauri IPC.
3. Frontend checks `typeof window.chrome?.webview?.postMessageWithAdditionalObjects === "function"`. This is transport availability, not authorization or proof of a disk-backed File.
4. Perform a namespace-specific, zero-file hello after listeners are registered. On its received args, QI/cast for args2. Do not cast the controller or `ICoreWebView2` to an event-args interface. Hello must not require a File or read any path; collection extraction can be deferred until a submit.
5. Mark capability `candidate` until an actual valid submission yields a collection, exactly one non-null File interface, and a nonempty path. Record errors by stage/HRESULT. `E_NOINTERFACE` is unsupported capability, not a crash. A successful hello alone does not certify all File instances.
6. Attach-before-ready handshake/retry avoids losing a message while `.build()` starts navigation and `with_webview` attachment is still pending. Never advertise native ready based only on scheduling the closure.

Microsoft recommends runtime feature detection rather than assuming installed SDK APIs are supported by every customer's runtime. [Microsoft versioning guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/versioning).

This audit did not query or launch an actual WebView environment. Its runtime version, File marshaling behavior, synthetic/pathless File behavior, registration success and two-listener delivery remain unmeasured. A pathless/synthetic File must never be treated as a real path; if that condition occurs, classify it explicitly rather than guessing a location.

### 5.2 Origin and window binding

- Use **native args.Source** for the sender URI and the attached core's current `Source` for the current document. Never accept renderer-supplied `origin`, `windowLabel`, URL or path as identity.
- Parse with `tauri::Url`; compare scheme, normalized host, effective port and explicit allowed document paths. Reject userinfo, opaque origins, malformed URLs and prefix tricks such as `tauri.localhost.evil`, `tauri.localhost@evil`, wrong ports, `file:`, `data:`, `blob:`, and `about:blank`.
- For this default Windows production configuration, cached Tauri code constructs **`http://tauri.localhost`**; it is not `tauri://localhost` on Windows. The configured development origin is **`http://127.0.0.1:5177`**. Admit the dev origin only in an explicitly development build, not as an always-on production exception. If HTTPS scheme is intentionally changed later, update and test the policy rather than allowing both speculatively.
- Register only the top-level core listener. Do not register frame message listeners or relay arbitrary iframe messages. The core and frame message events are distinct. Same-origin script/frames remain part of the web-content threat boundary; this is not protection against same-origin XSS. [Microsoft top-level event contract](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2?view=webview2-1.0.2420.47#add_webmessagereceived).
- Bind state to the exact created WebView instance plus a fresh host instance ID, not just the reusable label `main`. Compare the callback sender against that core's COM identity on the STA; do not use an unvalidated message label or dereference an old raw pointer.
- Invalidate nonce/tickets on navigation start, renderer failure, actual window destruction and instance replacement. A same-origin reload still invalidates them. Treat source changes conservatively, including history/path changes outside the approved document. Require a new handshake before re-enabling.
- Before sending any response, recheck current source, instance and navigation epoch. Post JSON serialized by `serde_json` to that specific core; never concatenate attacker-controlled values into JavaScript and never broadcast paths via global Tauri events. Responses should contain only scoped tickets/status, not source paths. A navigation can race asynchronous delivery, so response correlation must also reject old epochs.

The raw listener is **outside Tauri command ACL/invoke-key validation**. Existing `core:default`, dialog permission and asset scopes do not enforce its schema or origin checks. The current null CSP is a relevant XSS risk, not something changed by this audit. Origin/nonce checks reduce cross-document confusion; they do not turn compromised trusted-page JavaScript into a safe principal. [Microsoft security guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security).

## 6. Extended design considerations (not all selected)

Everything in this section is a proposed narrow contract, not a currently exposed API. Numerical ingress limits are suggested engineering bounds; existing audio limits are identified separately.

### 6.1 DOM ownership and message schema

Only the dedicated external-reference zone should accept external Files. In the synchronous drop callback, capture the original `File` objects before any await; DataTransfer is not a persistent store. Do not reconstruct them with `new File`, replace them with name/size objects, or read nonstandard `.path`.

Require exactly one file, an allowed extension and a finite integer byte size within the audio cap before requesting admission. Distinguish `Files` from the organizer's two custom MIME types. Do not install a global capture-phase drop handler, blanket `stopPropagation`, global `preventDefault`, or change draggable attributes. A zone-local drop/dragover can prevent file-navigation default only for its intended file input; handle unsupported file input visibly without turning it into organizer work. A source-internal outbound transfer already in progress should make reference admission busy, without consuming, cancelling or reusing its OLE transfer-intent token.

`event.isTrusted` and zone hit-testing are UX checks, not native proof of a physical user gesture. The native contract cannot infer drag provenance from a File alone.

Use the section 4 string candidate for initial validation, with a fixed namespace prefix and a small JSON envelope whose allowed submit fields are:

```text
version: 1
operation: "submit"
instanceId: host-generated UUID
navigationEpoch: host-issued bounded integer
ownerId: current registered ReferencePicker lifetime
nonce: host-issued per-document secret
requestId: host-issued one-use UUID
declaredCount: 1
files: [{ name: basename, size: integer, lastModified: integer, type: string }]
additionalObjects: [the original File] passed separately, not in this JSON
```

Unknown fields and duplicate JSON keys must be rejected by the typed parser. Do not include fields such as `path`, `directory`, `command`, `method`, arbitrary callbacks, or worker method names. Typed metadata is advisory: size/type/name do not grant filesystem authority. MIME can be empty; file acceptance ultimately depends on supported extension and backend decode/validation. Metadata mismatch is an error, never a path-reconstruction opportunity.

### 6.2 Admission and replay state

Suggested limits: 1 File per submit; 16 KiB decoded UTF-8 control envelope and a separately bounded UTF-16 source/message read; filename at most 1,024 UTF-16 units; MIME at most 256 bytes; source URL at most 8 KiB; path at most 32,767 UTF-16 units. Reject nested/oversized/invalid JSON before allocation into a general unbounded structure. The existing audio cap is **30 MiB = 31,457,280 bytes**, nonempty, with decoded duration at most **3,600 seconds**. Count first, then index; do not silently choose the first item from a multi-file drop.

Suggested state machine:

`Unavailable/Attaching -> Ready(document) -> Reserved(request) -> PathResolved | NativePathUnavailable -> Consumed(job or staging lease) -> Terminal`.

- Host generates the per-document nonce, e.g. two independent v4 UUIDs, and each request ticket. Never derive secrets from clock time, filename or `Math.random`.
- Bootstrap hello may have zero objects and no prior nonce, but requires validated native source/instance, a fixed schema and bounded rate. It grants no file read. Subsequent reserve/submit/status/cancel require the nonce and current owner/document binding.
- At most one reserved/submitted reference per owner and one admitted preparation job for the current backend. Reserve expires after 15 seconds using a native monotonic clock. A proposed admission limit of two new tickets per second with a burst of two bounds accidental storms; it is not a whole-WebView DoS guarantee.
- Atomically consume the request ID before queueing work; the same ID cannot bind a second File. Duplicate delivery returns the same outcome or `already_consumed`, never starts a second job. Keep bounded terminal receipts, e.g. at most 64 records for up to 120 seconds; reject unknown/expired IDs. Do not evict a live reservation to accept a new one.
- Bind ticket to owner, window instance, document epoch, selected native path record, deadline and operation. Renderer-supplied generation alone cannot authorize an ID absent from the host table.
- Cancellation before consumption revokes admission. Cancellation racing a consumed job requests cancellation of that particular backend job and suppresses late UI activation; it does not claim synchronous I/O/model termination. Status polling of the same ID is permitted after a lost reply, but cannot replay admission.
- An ambiguous submit timeout is **not** permission to stage bytes or start again. Query the same request's status, or explicitly cancel and resolve ownership. Transport acceptance, path resolution, job queued, and reference completed are distinct states.

Application-level limits cannot prevent WebView2 allocating its inbound message first; Wry also reads/allocates strings before this additional listener can reject them. This architecture is not a hard memory sandbox against malicious same-origin code. Do not claim the 16 KiB parser budget bounds all WebView2/Tauri allocations.

### 6.3 Unselected alternative: keep the path native and redeem a ticket

This alternative is not the user's frozen resolver-with-JSON-path-reply contract. It would require separately agreed scope. Its frontend/native shape would be:

```text
reference_ingress_capabilities() -> capability/reason/limits for caller instance
reference_ingress_reserve(ownerId) -> document-bound requestId/nonce/deadline
WebMessage submit + [File] -> PathResolved(requestId), without a path response
reference_ingress_consume(requestId, ownerId) -> ReferenceJob
reference_ingress_status(requestId) -> stable ingress/job receipt
reference_ingress_cancel(requestId, ownerId) -> truthful cancellation receipt
```

These are operation names, not a requirement to place every operation on raw COM messaging. Reserve/status/consume/cancel can be narrow Tauri commands using the real caller WebView plus the same native state; raw File transfer needs the additional-object listener. Never add a generic renderer-controlled “resolve any path” proxy.

`consume` uses only the native path stored by the File callback to call the existing `start_external_reference { path }` internally. Do not return an absolute path to JS and then trust it on a second call. Add only explicit reference ingress methods to `DesktopApi`; preserve `ReferencePicker`'s API-owner, sequence, mounted and poll ownership checks. Preparation still must not switch search results automatically: the existing explicit activation button remains the owner of that action.

The existing chooser at `desktop/src/ReferencePicker.tsx:39` already calls `start_external_reference` with a chosen path. `desktop/src/lib/backend.ts:26` also exposes a generic worker-request route today. This audit's ticket rules protect the **new ingress route**; they do not retrospectively restrict every existing path-based command or establish whole-app least privilege.

`src/sfx_model_kit/reference_preparation.py:46` rejects relative paths, URLs, device namespaces, invalid components/streams and unsupported extensions. Lines 82 and 136 check regular-file metadata, final-component link/reparse attributes, byte limits, open-handle identity and double-pass hashes. `start` at line 346 admits one active preparation. Reuse these checks, including WAV/MP3/FLAC/AIF/AIFF/OGG, rather than invent a second permissive path policy.

Native File.Path is a path, **not an open read capability, immutable byte snapshot or TOCTOU guarantee**. Revalidate/read on the worker; vanished, changed, nonregular, inaccessible, stream/device, malformed, or over-limit paths must fail closed. Empty path is a separately classified lack-of-path outcome. Do not canonicalize a denied path into a different acceptable source. The existing checks are not proof against every ancestor-junction/symlink or adversarial filesystem race; stricter parent/handle policy needs focused tests. UNC syntax is presently accepted, and a network read may block until the OS returns; never run it on the STA or claim immediate cancellation.

### 6.4 Native lifetime

Maintain a UI-thread-owned registration record containing instance identity and only this bridge's tokens. Retain/remove message, navigation and process-failure listeners as one lifecycle. Partial attachment failure must unregister whatever succeeded and report unavailable. Repeated attachment must not add duplicate handlers.

Do not capture a strong core/controller in its own event handler, creating `core -> handler -> core` reference cycles. Prefer weak application state and generation-bound identity, with an explicitly UI-owned core/token registry for teardown. Avoid storing non-agile COM objects in `AppState` merely by adding unsafe `Send`/`Sync` implementations. Background completion reacquires/schedules onto the live main WebView and checks the generation before delivering anything.

Revoke all outstanding ingress tickets when the ReferencePicker owner is replaced/disposed. Already-consumed backend jobs need a tracked cancel/status path; they cannot publish into a new picker lifetime. Window destruction, reload and renderer failure clear ownership even if a label is reused. Remove only bridge tokens, never Wry's token. Treat failed removal on an already-destroyed core as teardown state, not permission to use its pointer later.

## 7. Unselected comparison: bounded binary staging

Binary staging transports file content to a new owned file. It **cannot recover or claim the original absolute path**. It is not selected for the frozen increment: API unavailability must produce an explicit capability error and offer the chooser. The following is comparison material only, not authorization to implement fallback.

| Condition | Proposed behavior |
|---|---|
| JS additional-object API absent, or verified args2 `E_NOINTERFACE` | Native path unavailable; offer bounded staging if that implementation is separately available, otherwise keep the existing chooser. No installation prompt or silent runtime upgrade. |
| Valid original File reaches a supported native adapter, but no disk-backed path is obtainable | Explicit `native_path_unavailable`; staging can represent those bytes honestly. Exact HRESULT/pathless behavior remains a runtime test case. |
| Invalid origin/nonce/ticket/window, replay, malformed envelope/count/type, invalid path, permission denial, excessive size, busy job or cancellation | Reject. Do not downgrade to staging to bypass rejection. |
| Timeout, vanished window, failed registration, failed delivery or unknown COM error | Indeterminate/bridge failure; do not silently classify as pathless. Resolve status or use explicit chooser/retry. |

Comparison:

| Property | Native-path primary route | Bounded binary fallback |
|---|---|---|
| Renderer transfer | One small envelope plus original File object | Entire content crosses IPC in bounded chunks |
| Filesystem identity | Native-supplied source path, revalidated later | Newly created owned staging path; original path unknown |
| Existing preparation | Worker already creates an owned copy and decodes it | Extra staging file, then worker's existing copy unless a separately audited owned-source contract is added |
| Availability | Requires supported WebView2 File marshaling | Requires readable File bytes and a separate staging endpoint |
| Main risks | IPC coexistence, document binding, COM lifetime, path races | Quota/memory/disk, offset/replay, partial writes, cleanup and misleading provenance |

Future staging contract should be `begin -> append -> finish -> consume/cancel`, all under the same instance/document/owner checks:

- One active upload, at most 30 MiB, fixed **64 KiB maximum byte chunks**, one append in flight, explicit acknowledged next offset. Exact monotonically increasing offsets; retries either return the existing identical-chunk receipt or reject, never append twice. Native counts actual bytes, not just declared size.
- Read via `file.slice(offset, end).arrayBuffer()`, not a whole-file `arrayBuffer`, giant JSON byte array, data URL, or unbounded base64 message. Keep the original File alive only for the bounded upload lifetime; release references on all terminal paths.
- Tauri already supports binary command bodies: `invoke(command, Uint8Array, { headers })` maps to octet-stream in `tauri-2.11.5/scripts/process-ipc-message-fn.js:9`. Native commands can accept `tauri::ipc::Request<'_>`, inspect `body() -> &InvokeBody`, match `InvokeBody::Raw(Vec<u8>)`, and inspect `headers()` for tightly validated ticket/offset metadata. This is not the current generic `worker_request` JSON signature.
- Tauri's own IPC can fall back to postMessage and turn nested bytes into JSON arrays. Explicitly test that route: either decode an equally bounded validated byte array or fail visibly to chooser. Do not assume every invocation remains zero-copy/raw, and do not increase worker frame limits to fit a whole file. Current Rust worker request maximum is **1 MiB** (`desktop/src-tauri/src/worker.rs:30`).
- Rust writes only below a proven E-only, application-owned staging directory, using generated IDs, exclusive creation, no renderer-supplied output path and no traversal components. Canonical parent/reparse checks and recorded file identity guard cleanup. Display name is separate metadata; generated staging names must not be presented as the original path. Current portable layout rejects C:, but is not itself an E-only assertion: explicitly validate the chosen staging root on E:.
- Suggested idle expiry 30 seconds and total upload expiry 5 minutes, with a bounded cleanup queue and disk quota including native staging plus the existing worker copy. Stream a native SHA-256 and require exact final byte count before atomically publishing a staging lease; codec/duration validation still belongs to the existing worker. A hash labels bytes, not original-file provenance.
- Keep the staging lease until the worker no longer needs the source. Existing `start_external_reference` returns a **queued** job before its thread copies source bytes. Deleting staging as soon as that response arrives is a race. With the current protocol, retain through a terminal job state; earlier release requires a new explicit source-acquired acknowledgement. Cancellation likewise retains it until the reader is finished.
- Timeout, abort, unmount, navigation, failed decode, crash recovery and normal completion require bounded identity-checked cleanup of only owned files. Never recursively delete a path supplied by JS, delete source audio, or treat another instance's active upload as an orphan.

No staging endpoint, data directory, temporary audio or fallback code was created by this audit. Native-path unavailability is not a reason to substitute a fake `File.path` fixture in acceptance tests.

## 8. Verification seams and remaining gates

Tests listed here are **proposed and not executed**. They separate pure contracts from native runtime and physical evidence.

| Seam | Required cases and assertions |
|---|---|
| Pure origin/schema policy | Correct release/dev origin; wrong scheme/port; username/host-prefix tricks; invalid UTF-16; oversized/deep/duplicate-key JSON; unknown operations; fields named path/command; max-boundary values. No accepted source derives from JSON metadata. |
| COM extraction adapter | Inject fake sender/args/collection/file interfaces: None, QI failure, zero/two/huge count, null entry, non-File object, empty Path, getter HRESULT, long/non-BMP path. Every allocated string freed exactly once and failed input queues no work. Mocks prove adapter logic, not actual browser File marshaling. |
| Admission reducer + fake clock | Nonce, owner, instance and epoch mismatch; 15-second expiry; duplicate submit; replay after tombstone eviction; busy limits; cancel-before-consume; cancel/consume race; late completion; unknown status ID. Exactly one admission and no stale activation. |
| UI-thread registration abstraction | Callback attachment delayed past page startup; partial failure; duplicate init; navigation before reply; close/recreate same label; renderer failure; correct-token-only removal; no COM objects escaping to background workers and no retain cycle. |
| Narrow worker adapter | Only native-resolved tickets supply the worker path. No renderer path parameters. Job-start errors, disappearance/changed source, UNC blocking classification, regular-file/30MiB/1h rules, backend busy and cancellation ownership remain truthful. |
| ReferencePicker frontend | Real standard File fixtures passed as additional objects, not `.path` stubs; synchronous drop capture; one-file rejection; internal organizer MIME types untouched; no global event interception; disable while busy; API replacement/unmount/poll/late reply/activation tests extend current ownership cases. |
| Staging adapter | 64KiB/+1 limits; exact offsets; duplicate chunk retry; declared/actual mismatch; disk full; unknown lease; raw-to-JSON fallback; cancellation at append/finish/consume; E-root escape/junction/cleanup identity; no unlink until worker terminal. |
| Static invariant checks | `.disable_drag_drop_handler()` remains in main builder; no ingress Register/RevokeDragDrop, clipboard calls, new IDropTarget, native handler enabling, asset scope expansion, IPC-global monkeypatch or production dev-origin wildcard. Existing outbound source and contract tests remain unchanged. |
| **Authorized isolated WebView later** | Register alongside actual Wry IPC; compare object/string messages and observed HRESULT/listener ordering; test ordinary invokes and forced IPC fallback; reload/close/failure; verify a disk-backed File's exact Unicode path, virtual/pathless File behavior, no leaked callbacks and bounded diagnostics. Keep profile/temp/logs on E:. This still launches a WebView and is prohibited during this audit, even if described as headless. |
| **User-run R9 later** | Real Explorer-to-reference drop, rejected multi-file/drop outside reference zone, organizer collection/playlist reorder, outbound whole-file/selected-clip delivery and cancellation in the real target DAW before/after ingress, repeated interleaving, and window responsiveness. Source/static tests cannot upgrade these rows. |

Source-level integration acceptance must explicitly decide whether the string candidate's Tauri console errors are acceptable. If not, native multicast proof for the object candidate or a separate approved integration is required; this audit supplies no permission to remove the existing IPC listener or change the drop target.

## 9. Read-only verification receipt

- Confirmed installed API definitions, callback expansion, matching Windows ABI versions, cached package presence and official runtime introduction.
- Verified 13 selected crate archive SHA-256 values against `Cargo.lock`, and 17 selected inspected crate files against those archives entirely in memory.
- A pre-document protected-file manifest covers 244 source/test/script/document/config/manifest files, excluding generated caches and this new audit document. Aggregate SHA-256 (sorted compact JSON mapping relative paths to their SHA-256 values): `bc8b90d6a25e55d9c0004f17734f69bb905c00ce910910d79e2ed05114f0af36`.
- The pre-document manifest is a baseline, not a claimed post-document integrity result. No production edit command was issued; a broader post-document comparison was not performed before the user's request for immediate bounded status.
- No compiler, dependency resolver, tests, runtime probes, GUI or real drag transfer was run. “API-feasible” is the ceiling of this audit's implementation claim.

**Next admissible implementation gate:** separately authorized offline bridge work using the installed 0.38.2/0.61 types, preserving drag configuration and proving pure policy/lifetime contracts first. Runtime/physical gates remain deferred until explicitly allowed. R0-R9 remains active and unchanged.

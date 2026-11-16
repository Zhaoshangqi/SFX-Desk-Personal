# Spider query still fails: native text-contract investigation

## User acceptance remains failed

The user retests1530 and still sees `蛛丝发射` translated to `The spiders fire.`, with robot voice results. This is the unresolved target, not acceptance of the earlier canonical vocabulary repair. No production ranking change, new build, launcher change, or accuracy improvement is delivered in this increment. Do not ask the user to reimport or reindex for this investigation.

## New native static evidence

The original EXE is read as data only, with SHA256 pinned to `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`. Existing Microsoft dumpbin disassembles bounded functions; the original executable/JavaScript is never launched, imported or evaluated. Function labels in the diagnostic script are working inspection labels, not recovered symbols or proof of runtime branch selection.

- Native text-encoder wrapper at VA `0x142E4EC00` calls tokenizer encode with the special-token flag set, copies u32 token/mask values to i64 buffers, constructs `[1,77]` shapes, supplies `input_ids` and `attention_mask`, requests `text_embedding`, and normalizes its float output by L2. Concrete call/shape evidence: `0x142E4EC36`, `0x142E4EC48`, `0x142E4EF5D`, `0x142E4EF64`, `0x142E4F1FA`, `0x142E4F21D`, `0x142E4F339`, `0x142E4F5BD`.
- These recovered operations agree with the inspected personal runtime. They do not establish the active tokenizer initialization, preceding native query text, native ranking equation, or selected runtime provider.
- The bounded tokenizer sidecar subsequently recovers the actual static initializer at `0x142E4DB20`: fixed right-padding77, pad ID1, type ID0, `<pad>`, truncation maximum77 with stride0. Its successful-load copy chain reaches engine+0xAF8. Special-token count is reserved before truncation and the addition flag is enabled. These static settings agree with the personal runtime, closing the previously missing initializer link; an actual running query's token array is still not captured. Full addresses, dataflow and limits: `.cache/spider-static-followup-20260909/TOKENIZER-INITIALIZATION.md`.
- Pre-embedding processing includes mixed Chinese/Latin boundary handling and a211-entry replacement table. The table is addressed at VA `0x143D0CDB8`, occupies6752 bytes, and is consulted by the function at `0x142E50780`. None of its source strings occurs directly in the exact spider, FPS or `armor` controls. Blindly importing that table would not demonstrate a fix of these cases.
- Native post-translation and query-cleaning functions exist, but no complete target-specific effective input or final scoring contract is recovered here. Do not infer that the public translation implementation exactly reproduces the native decoder just because it agrees with our exporter.

Static evidence: `.cache/spider-native-text-20260909/text-function.asm`, `function-receipt.json`, `preprocessing-table-check.json`; helper `scripts/inspect_native_search_contract.py`.

## Runtime-version hypothesis tested and rejected

The shipped personal Python runtime reports1.29.0. The original installation's Microsoft ONNX Runtime DLL reports1.24.4 through its public C API. This is a real environment difference, so it was tested without changing either installation.

`scripts/compare_ort_text_runtime.py` copies only that Microsoft inference DLL to the E-drive QA directory, checks its byte hash, loads the exact copied path in an isolated Python process, and verifies the actual module path with GetModuleFileNameW. It calls the public C API, not SoundSeeker functions. A separate process runs the existing Python1.29 runtime. The only new download is Microsoft's [versioned C API header](https://raw.githubusercontent.com/microsoft/onnxruntime/v1.24.3/include/onnxruntime/core/session/onnxruntime_c_api.h), stored on E and hashed in the comparison receipt. No package or runtime installation is changed.

Both paths use the same local ONNX weights, exact77-element token/mask inputs, CPU provider, one intra-op thread, graph optimization enabled, memory pattern disabled and CPU arena disabled. The same owned141638-primary-vector snapshot supplies ranking; neither run scans audio or writes an index.

| Exact CLAP input | Embedding cosine between runtimes | Top3 same | Top12 same |
|---|---|---|---|
|`The spiders fire.`|0.99998665|yes|yes|
|`armor`|0.99997962|yes|no|
|Supplied FPS query's existing English translation|0.99998111|yes|no|
|`laser gun firing`|0.99998337|yes|yes|
|`robot voice`|0.99998140|yes|yes|
|`Dogs barking far away.`|0.99998510|yes|yes|

The small numerical differences can reorder near-ties, so this is not bitwise parity. Crucially,1.24.4 still returns `ROBTVox_Voice Affirmative 01_B00M_ONE.wav`, `ROBTVox_Voice Affirmative FX 01_B00M_ONE.wav`, and `ROBTVox_AI Female Status Report 04_B00M_ONE.wav` for the spider translation. Changing the runtime version therefore does not explain or fix the reported relevance gap.

Final runs exit0: `.cache/spider-native-text-20260909/reference-runtime-verified.log`, `product-runtime-verified.log`. Detailed receipts: `reference-runtime.json`, `product-runtime.json`, `runtime-comparison.json`, plus the two embedding NPZ files. The comparison verifies all six query IDs/masks, model hash and primary count, and the reference DLL hash against the source DLL. This is six diagnostic controls, not a full test suite or original application acceptance.

## Frontend request contract and missing controlled observation

The independent cached-frontend audit finds AI mode maps to native `precise`, and the in-process adapter sends query/mode/filters/personalization but omits the UI's top-k/auto-threshold arguments. This is not equivalent by definition to our `hybrid` mode. It identifies a concrete native-default boundary to verify, not a formula to guess. Details and exact UTF-16 offsets: `.cache/spider-static-followup-20260909/FINDINGS.md`.

Original English history row93 is a useful saved result, but lacks all original mode/filter/preference settings. A fresh controlled original search was requested: AI mode, all libraries, preference ranking disabled, exact English `The spiders fire.`, screenshot including the input and first results. It bypasses Chinese translation and can distinguish an effective-search-path difference from old history/settings confounds. No answer to that request is assumed.

## Safety and delivery limits

All authored scripts, diagnostics, the downloaded header and copied Microsoft runtime stay under E. No original app execution/control, login/trial alteration, source-audio access, UI/clipboard/DAW action, new model download, original-index edit, or live personal-profile QA occurs. The Microsoft DLL is executed only as an isolated inference dependency; do not describe the entire investigation as static-only. The approved global team-index read and public header download do not transmit user queries or index content.

1530 remains the selected package, with the earlier canonical vocabulary repair intact. Current work does not demonstrate original-ranking parity or a fix for the user's screenshot.

Final package integrity recheck: app SHA256 `03049bd6db726b6490cd581aa6a5957f4b0e0769d2a4ce8adb7d52524a9c1161`; worker SHA256 `98de608e1d31ccfc42b76a773e573e831b46395d38a8ef46f90ce20bda8a41c0`. Root launcher still points to1530. The bounded investigation is handed off with the exact unresolved effective-input/ranking gap and the requested controlled original English observation; no successful relevance fix is implied.

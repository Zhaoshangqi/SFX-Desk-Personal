# R2C reference input and audition verification

Status: this R2C increment is implemented, independently reviewed and verified in a fresh isolated package. This is progress, not full-product completion. Full R2 remains in progress; R3–R9, all 57 features, real desktop/DAW receiving and perceptual quality remain open.

## Original evidence and chosen boundary

The read-only audit `2026-09-08-reference-input-original-audit.md` revalidated the original EXE and 26 cached extracted resources. It proves a top-bar reference modal, dedicated File selection/drop area and explicit search submission. Missing upload/CSP/native resources do not prove the original global OS-drop routing. Reference-specific audition was not found in the inspected modal; the new audition is approved project functionality, not a claim that this exact original control was recovered.

The optional WebView2 additional-object path bridge was rejected after the installed Wry/Tauri listeners showed a message coexistence conflict. See `2026-09-08-reference-ingress-native-audit.md`. No COM bridge, IPC-global patch, new native dependency or enabled WebView drag handler ships. Existing outbound drag and `.disable_drag_drop_handler()` remain unchanged.

## Implemented backend contracts

- A captured DOM File is sent through authenticated local Worker RPC in at most 192 KiB decoded chunks, under the existing 1 MiB request bound. Exactly one nonempty WAV/MP3/FLAC/AIF/AIFF/OGG, at most 30 MiB, is accepted. Files, URLs and display names never grant arbitrary native path authority.
- The private upload store caps outstanding sources at four, verifies strict offsets/base64/declared size, supports identical acknowledged chunk retries, hashes a fully read-back sealed file and starts one reference job idempotently. Staging stays under E-drive owned cache. No original audio/index/installation writes occur.
- Release returns `{released:true,pending:boolean,jobId?:string}`. Active sources are retained until preparation terminates; unknown job eviction permits cleanup. Unclaimed uploads expire on store operations; claimed sources do not expire merely because of idle TTL. Recovery rejects old tokens and only reclaims verifiably owned marked objects with no previous-owner readers. Unverifiable remnants remain quarantined, not force-deleted.
- `ReferencePreparation` retains a private source map only as long as its job snapshots; completed descriptors, history and backup gain no path field. Display names survive generated staging filenames. Lazy preparation/upload/preview initialization is serialized and refuses new initialization after close.
- `preview_external_reference(job_id)` looks up completed retained content identity, not arbitrary frontend paths. It is in the media lane with its own `reference_preview` scope. Bulk upload stays in maintenance; neither occupies the query or priority control lane.
- Audition verifies the prepared SHA before decoding a missing cache, uses the first audio stream and an explicit allowed demuxer, and produces complete 48 kHz stereo PCM16 WAV plus at most 600 peaks. Duration must match the prepared reference within one output frame, with a one-hour sentinel rather than silent truncation. This is a listening copy, not the multichannel master or mono CLAP input.
- Complete audio/metadata generations publish together before request commit. Existing verified audition can be reused after source/staging disappearance; cache validation includes decoder identity and complete WAV/metadata checks. Failed/cancelled audition never reruns CLAP or invalidates an already usable reference vector. Old playable generations are not implicitly evicted; global cache management stays R8.

## Evidence to date

| Evidence | Result | Location |
| --- | --- | --- |
| Parent integration RED | 13 failures, including eight duplicate lazy constructors | `.cache/reference-input-integration-red.log` |
| Native scope RED | `reference_preview` deserialization rejected | `.cache/reference-input-native-red.log` |
| Initial parent integration + existing preparation/scheduler | 108 passed | `.cache/reference-input-integration-green.log` |
| Parent upload/preview dispatch and lane integration | 18 passed | `.cache/reference-input-dispatch-green.log` |
| Upload owner final | 140 focused and 12 adjacent passed | `.cache/r2c-upload-owner` |
| Audition owner | 191 passed, including 86 new tests and actual synthetic FFmpeg | `.cache/reference-preview-evidence/final-backend-01.log` |
| Parent browser chunk helper | 81 passed | `.cache/reference-chunk-parent.log` |
| Complete native suite | 166 passed, 3 explicit ignored fixtures | `.cache/reference-input-native-final.log` |
| Independent integrated job/cancellation review | 18 passed; reviewed source hashes unchanged | `.cache/reference-input-review-current.log` |
| Independent media boundary review | 364 combined passed, including 33 additional cases; module/test hashes frozen | `.cache/temp/reference-media-review/frozen-final.log` |
| Parent outgoing clips/preview identity/external search/snapshot compatibility | 99 passed | `.cache/reference-input-compatibility.log` |
| Parent final combined backend | 459 passed in 746.84 s; five integration/module source hashes unchanged | `.cache/reference-input-backend-reviewed-final.log` |
| Parent final full frontend | 551 passed, 30 files | `.cache/reference-input-frontend-parent-final.log` |
| Final independent frontend | 233 passed, including 40 unchanged independent cases; 64 hashes unchanged | `2026-09-08-reference-frontend-review.md` |
| Fresh Worker + TypeScript/Vite + optimized native build | exit 0; no SkipWorker | `.cache/build-reference-input-reviewed-candidate.log` |

These groups overlap and are not summed as a unique total. Owner evidence is distinguished from parent final review and packaged acceptance. The independent review's initial wrong-interpreter import failures are environment/collection errors, not product RED; project `.venv/Scripts/python.exe` is required and no installation was needed.

The parent `.cache/reference-input-reviewed-integration.log` run loaded an older review test before its `deferred` assertions were corrected to the already frozen `pending` receipt. It reports 32 passed and two test-contract failures, not two production defects. The review's subsequent frozen 18-case run checks the corrected receipt, cancellation target and active-copy lifetime. Both independent reports (`2026-09-08-reference-input-review.md`, `2026-09-08-reference-media-review.md`) report no confirmed current production defects within their boundaries; neither claims complete application acceptance.

The first full backend run found an existing review assertion fixed to exactly three scheduling scopes. The test now exercises all four scopes for 100 generations and still asserts bounded retained contexts and dead old tokens; wrong-method use of `reference_preview` is also rejected. Production code was not changed to satisfy this stale assertion. The corrected cancellation-review file passes 34 cases and the final combined backend passes all 459.

Frontend independent review reproduced additional real lifecycle bugs: cancellation acknowledgement was mistaken for terminal completion, replacement could dispatch a new upload while the old job was still active, and failed DOM-upload cleanup retried a permanently rejected promise rather than the retained cleanup operation. These are fixed with serialized, terminal-aware retirement and a retained stateful cleanup retry. All unchanged independent cases pass against the final frozen sources. Historical 505-pass evidence predates these additions and is not used as their acceptance.

## Final candidate and packaged proof

Candidate: `portable-candidates/reference-input-reviewed-20260908-2250/SFX Desk Personal/SFX Desk Personal.exe`. Default data remains independent; no old index is silently inherited and no desktop was launched. Package `使用说明.md` documents both input routes, explicit preparation/search/audition, cancellation retry and existing waveform/REAPER gestures.

- App SHA256: `69de023954a8a12b3d9a4d0797f72ea28502d36980ed19133dc469af9ba022d5`.
- Worker SHA256: `95cd7c8e157c75653af0e678fee245cfe025bb3969c4d290abaec2fdbc900e99`.
- `reports/reference-input-source-manifest-2026-09-08.json`: 93 production/config hashes, checked before and after build and after parent frontend verification. The five added production files are the upload store, audition cache, browser uploader, reference lifetime helper and audition component. Existing runtime/vector/retrieval-policy files are unchanged from the prior manifest; service/scheduling integration and UI ownership changed.
- `reports/packaged-worker-2026-09-08-225506.json`: actual packaged CLAP/UCS/translation, search policies, paging/refinement, organization/backup, cancellation and rendering pass. The normal Worker EOF exit is 0. The synthetic source files remain unchanged; a 48 kHz mono clip is exactly original frames 12000–36000 and remains after Worker shutdown.
- New actual File-byte path sends a 576044-byte, three-second stereo fixture in three bounded chunks; duplicate append, seal and start preserve bytes/job identity. The original Chinese display name and staged SHA survive preparation. Keyword search responds during reference preparation. Reference audition is exactly 144000 stereo PCM16 frames, sample-for-sample equal to the synthetic source, with bounded peaks. Independent reference-preview cancellation is exercised; after staging release, the verified audition cache and prepared-vector search remain usable. Audition also survives Worker shutdown.
- The single synthetic warm-worker/model sample measures upload/seal 0.286 s, preparation 0.430 s, first audition generation 0.545 s and verified audition-cache hit 0.150 s. These are not cold-start, p95, 30 MiB throughput, full-catalog quality, device playback or SoundSeeker comparative benchmarks.
- `reports/packaged-reference-input-history-2026-09-08.json`: the same Worker hash passes five durable-history fault/restart scenarios using ten hidden owned Workers. All processes exit and readers stop; six normal EOF exits are 0, four deliberately killed fault fixtures exit 1. No user process is stopped.
- Old `portable` and `retrieval-reviewed-20260908-2107` App/Worker hashes are retained for before/after checks in `.cache/reference-input-preserved-packages-before.json`. No original installation/index/source audio, model weights, system configuration or C-drive installation is changed.

## Open verification gates

Synthetic exact samples do not prove subjective listening quality. DOM tests do not prove WebView OS File drop, audio device playback, OLE/clipboard or REAPER receiving. Reference audition claims peers on an authorized `playing` event; existing source/Studio playback callbacks stop reference audition, and the stale region-play promise is guarded. This is not a rewrite or device acceptance of the complete playback engine. No desktop, browser, DAW, clipboard or OLE operation is controlled for this increment. Persistent search nodes, full-scale relevance/concurrency evaluation and all remaining R3–R9 work stay in the full plan.

# Independent reference-media backend review — 2026-09-08

## Scope and conclusion

Reviewed the frozen `ReferenceUploads` and `ReferencePreviewCache` implementations against `docs/superpowers/plans/2026-09-08-reference-input-preview.md`. This review owns only `tests/test_reference_media_review.py` and this report. No production module, owner test, original installation, original index or original source audio was edited. All manipulated audio and replacement paths are disposable review fixtures on E:.

**Final finding: no reproducible contract failure in the reviewed snapshots.** The final frozen-module run passed all 364 tests. There is no genuine review RED to preserve and no production fix recommendation. The independent tests are additional boundary coverage, not fabricated RED/GREEN evidence. Do not weaken passing assertions or edit the owners' modules just to create a failing run.

The existing exclusive worker data-root owner is the trust boundary. This review does not require authentication against a malicious same-user disk writer. Replacement tests model identity/cleanup refusal inside owned fixtures, not an expanded hostile-filesystem security guarantee.

## Frozen inputs

SHA256 values checked before and after the final run, with an exact match for all five files:

| File | SHA256 |
| --- | --- |
| `src/sfx_model_kit/reference_upload.py` | `8e7d696a37f712479b369a1de3743f3779530c5b90ed749af9eec73e8b5f6fd4` |
| `src/sfx_model_kit/reference_preview.py` | `dbf0a09b80370152e4c7839ef883f6db78364638e309860a0e367b695aa8f20e` |
| `tests/test_reference_upload.py` | `6376eb2c16bab0a4ad339f8b4d83509a45836009d906ca06a8b1fbc4b0811830` |
| `tests/test_reference_preview.py` | `05224c06425a65a51f6d37f4385b2a8ea2afdfa838f6c5bb17bf061049c9f1bc` |
| `tests/test_reference_media_review.py` | `58fd92c5f6543d263f470f53eb15c6c830061b199ef596688b40f3c4daa840aa` |

The preview module/test hashes match `.cache/reference-preview-evidence/frozen-api.log`. That owner handoff's historical 191-pass result is not substituted for the independent runs below. The live upload suite contains additional tests beyond the earlier 131-pass handoff; the reviewed combined upload/preview suite collected and passed 226 tests.

## Verification evidence

All review logs and pytest fixtures are below:

`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\temp\reference-media-review`

| Run | Result | Log |
| --- | --- | --- |
| Owner upload and audition suites | **226 passed**, 77.76 s, exit 0 | `owners-snapshot.log` |
| Independent focused additions | **33 passed**, 27.23 s, exit 0 | `focused-01.log` |
| Final frozen combined and adjacent suites | **364 passed**, 129.44 s, exit 0; no failures or skips | `frozen-final.log` |

`freeze-before.log` and `freeze-after.log` record the production, owner-test and independent-test hashes around the final run. `Compare-Object` returned no differences: `FROZEN_MODULE_AND_TEST_HASHES_MATCH`. This freezes the two reviewed modules and their three test files, not the parent's entire integration/build dependency tree. Final total: 33 independent additions, 226 upload/audition owner cases and 105 adjacent preparation/preview cancellation/identity cases.

### Reproduction

Run in `E:\zhaoshangqi\AI\soundseeker-model-kit` with existing offline dependencies. The final command explicitly selects the project venv and disables bytecode writes. It neither installs anything nor uses a system Python interpreter.

```powershell
. .\scripts\dev-env.ps1
$env:TEMP = 'E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\temp\reference-media-review'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
& .\.venv\Scripts\python.exe -B -m pytest tests/test_reference_media_review.py tests/test_reference_upload.py tests/test_reference_preview.py tests/test_reference_preparation.py tests/test_preview_cancellation.py tests/test_preview_identity.py -q --tb=short --basetemp=E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\temp\reference-media-review\frozen-final -o cache_dir=E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\temp\reference-media-review\pytest-cache *> E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\temp\reference-media-review\frozen-final.log
$testExit = $LASTEXITCODE
Get-Content $env:TEMP\frozen-final.log
exit $testExit
```

For the focused reproduction, select only `tests/test_reference_media_review.py` and use separate owned `focused-01` basetemp/log names. Pytest clears its explicitly selected basetemp on rerun; never point it at a source, data root, or another worker's fixture directory.

## Independent additions: 33 cases

| Boundary | Added reproduction and assertion |
| --- | --- |
| Multiple cache generations | Build two genuine FFmpeg generations, corrupt the lexically first metadata, delete the source, restart the cache and forbid copy/decode. The intact generation is returned and committed; neither generation changes. |
| Nonfinite/malformed prepared duration | Even an already valid cache cannot bypass NaN, positive/negative infinity, boolean, string or excessive duration rejection. The existing audio survives and the invalid request is not committed. |
| Six malformed source formats | Execute the real existing hidden FFmpeg against invalid WAV/MP3/FLAC/AIF/AIFF/OGG fixtures. Each raises `CalledProcessError`, publishes nothing, removes owned staging and leaves source bytes unchanged. |
| Source byte limit | A real file truncated to 30 MiB plus one byte is rejected before decode; no source-size stat mocking or giant decoded fixture is needed. |
| Cancellation inside actual copy | Run the real safe-copy helper and cancel only after a nonempty, incomplete block is physically written. `RequestCancelled` propagates, no decoder/model is invoked, staging is removed and the original fixture hash survives. |
| Source changes during decode | Change the original only after verifying the decoder receives a separate hash-matching copy. The complete audition retains the prepared hash/4800 frames and remains reusable after original deletion. This is valid snapshot behavior, not a source-race bug. |
| Invalid cache plus missing source | Inject NaN into an actual metadata peak, remove the source, and require `FileNotFoundError` rather than a bad cache hit. Existing audio and corrupt metadata are preserved. |
| Foreign staging directory | After real decoding, move the owned stage within the fixture root and replace its name with a foreign directory. Publication/cleanup refuses the changed identity without deleting the foreign file or saved owned output. |
| Concurrent lost-response retries | Eight synchronized append retries, eight seal retries and eight start retries all operate on one real upload. Acknowledged bytes occur once, seal SHA/path agree and exactly one starter invocation is admitted. |
| Duplicate/revoked operations | Repeated release, start, seal and append on a released token fail closed; a second active token/job remains usable and neither source is prematurely removed. |
| Lost-start job ID and capacity | Keep four upload slots occupied, lose the first start response, and release its token. The receipt identifies only that job; release and `cancelRequested` do not free its active slot. Each terminal state frees only that source on the next operation, leaving the other job and held sources intact. |
| Expiry isolation | An expired token cannot append, seal, start or release by borrowing a later upload or job. The replacement remains unchanged and starts only once. |
| Invalid chunks after valid prefix | Whitespace/noncanonical pad bits/malformed/Unicode/nonstring/oversized base64 leave a previously acknowledged prefix retryable. Subsequent valid bytes seal to the exact expected full SHA. |

## Existing failure-boundary coverage reviewed

- Source identity/full-disk hash checks, missing/changed-source cache hits and misses, preserved size/mtime mutations, private root and file replacement refusal, hardlinks and owner-marker crash recovery.
- Canonical strict base64 and offsets, six accepted suffixes, display-name limits, four-by-30-MiB capacity, exact retry boundaries, admission rejection retry, uncertain admission quarantine, partial-write rollback, failed rollback release and failed seal fsync.
- Active release deferral, terminal cleanup, job eviction, unreliable status retention, closed-store behavior, concurrent starts and recovery without reviving old tokens.
- Real short FFmpeg WAV/FLAC/AIF/AIFF/MP3/OGG decoding, stereo sample equality, resampling/full tail, first-stream-only OGG, metadata stripping, correct finite bounded peaks and immutable policy/decoder identity.
- Copy/decode/peak/publication cancellation, complete pair visible before commit, preserved complete pair on post-publication cancellation, publication and metadata errors, foreign replacement refusal, real hidden child cancellation/timeout/reaping and bounded stderr.
- Wrong decoder output format, truncated/corrupt WAV or metadata, deeply nested/oversized/nonfinite metadata, changed copied input/decoder and one-frame duration tolerance. The adjacent preparation suite separately covers nonfinite decoded PCM/model outputs; finite PCM16 audition output is not proof of accepting arbitrary nonfinite source samples.

## Integration notes, not bugs

- Upload release has exactly `{released: true, pending, jobId?}`. `jobId` belongs only to the released token's known claim; the server does not cancel that job as part of release. A second release fails closed rather than authorizing a different job.
- A valid audition cache can survive a missing/changed source. It still requires the current decoder executable and adjacent DLLs to be readable for versioned cache identity, as explicitly documented by the preview owner.
- An audition failure does not authorize deleting the completed reference vector or rerunning CLAP. The reviewed audition fixture forbids model construction/verification; full public RPC/vector-search isolation remains the parent's integration evidence.
- Unsafe/foreign replacement remnants are intentionally retained rather than recursively erased. Global cache maintenance remains outside this increment.

## Coverage limits and parent handoff

No actual contract bug or minimal fix is being handed back. Parent retains service/scheduling, public RPC responses, lost-start client cancellation targeting, packaged Worker/App verification and build/source-manifest integration in its nonoverlapping files.

The final suite verifies the real module behavior and synthetic byte/sample outcomes, not perceptual sound quality. Long-duration/decoder-cap coverage uses short real audio with scaled sentinels; it is not a full one-hour or maximum-memory/performance trial. Concurrent upload admission tests use deterministic quick job callbacks, not a second simultaneous exclusive data-root owner.

No GUI, browser, native app/DAW, OS file drop, clipboard/OLE, network, authentication or installation was used. Real OS-drop dispatch, playback/listening and DAW receiving remain manual gates. This review does not establish a packaged-build pass or completion of the broader product plan.

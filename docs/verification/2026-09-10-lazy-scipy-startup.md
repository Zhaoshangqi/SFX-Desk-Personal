# Lazy SciPy startup import - 2026-09-10

## Change and ownership

The only production change is in `src/sfx_model_kit/audio.py`: import `scipy.signal.resample_poly` inside `resample_audio`, after input validation and the same-sample-rate return. NumPy conversion, rate factors, SciPy arguments, output dtype and contiguity are unchanged. SciPy remains a required dependency; its import cost is deferred to the first operation that actually resamples, not removed.

Added `tests/test_audio_lazy_import.py` and isolated diagnostic helpers/evidence under `.cache/startup-scipy-lazy-20260910`. No service, eligibility, identity, ranking, workspace, schema, Rust, frontend, player or history production files were edited by this task. Parent owns worker prestart integration and packaging. No application was launched or rebuilt here, no real model was loaded, and no production profile or original D-drive source was opened.

## Fresh-process evidence

All four persisted samples use the existing isolated `.cache/first-use-20260910` profile, a fresh Python process and service, a real `RequestContext`, an empty hybrid query and 200-row pages. No cProfile, warmup, model load, audio scan or OS cache flush. The model-root argument is an intentionally absent path inside the isolated profile. Evidence filenames below are relative to `.cache/startup-scipy-lazy-20260910`.

| Sample | Module import ms | Construction ms | Workspace read ms | First browse ms | Import + construction + browse ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| `before-1.json` | 786.955 | 36.118 | 1.166 | 1373.713 | 2196.786 |
| `before-2.json` | 758.523 | 34.605 | 1.147 | 1327.008 | 2120.136 |
| `after-1.json` | 153.247 | 35.841 | 2.160 | 1277.216 | 1466.303 |
| `after-2.json` | 158.997 | 35.663 | 1.090 | 1305.242 | 1499.902 |

The two-sample median import cost is 772.739 -> 156.122 ms, a 616.617 ms reduction (about 80%). The combined measured stages are 2158.461 -> 1483.103 ms. Do not attribute the small browse fluctuation to the import relocation. These are descriptive samples, not GUI timings, cold-start guarantees or p95. Interpreter boot, packaged DLL loading, IPC, WebView/rendering and the parent's overlapping worker prestart are not measured. Prestart and import savings must not be simply added together.

### Preserved outlier

The earlier unmodified-source investigation observed **14847.302 ms (14.85 s)** for first browse, with module import 1304.104 ms and construction 448.922 ms. Eligibility was 786.380 ms, identity capture 469.632 ms and page hydration 94.106 ms. The excess was not attributed. `historical-outlier.json` faithfully transcribes that earlier stdout (tool chunk `ace55e`); it is explicitly not a fresh rerun or an original persisted sample. It is preserved but excluded from the lazy-import speedup comparison. OS cache was not flushed, so it must not be labelled a controlled cold-start baseline.

## Exact parity and hashes

Every new sample matches the original `eligibility-final-cold-hit.json` for all **141858 ordered result IDs**, total, complete rank-row hash, and first/second/last page IDs. The after samples also match the newly persisted before samples for complete member-signature hashes, all page record fields, executed options, snapshot metadata and workspace state. The isolated profile has no named workspaces; synthetic workspace regression tests cover scoped behavior separately.

All four samples report **157738 live revision checks**, **157738 eligibility hits** and **0 parsed metadata rows**. SciPy is loaded after browse in both before samples and absent in both after samples. Neither eligibility nor identity validation is skipped. Source hashes in every sample prove that only `audio.py` changed among the six tracked search-related modules, and the helper checks for source drift during each run.

- Before `audio.py` SHA-256: `9976cb14b506df64e1abd14ff8048f937008d00560a5b9a4d61ff0e253ea4dd2`.
- Candidate `audio.py` SHA-256: `17c58d1b0e16d10fe63d6744c3344ae746e8844e7eb885f9cf73bd755af6dd4f`.
- Rank rows SHA-256: `9b19c22ae3818f8a9f752f307dd24780fff18c39c89bc91500bdbb2e92d94967`.
- Member signatures SHA-256: `29f4978105a776c345b9bba9c9ff0802acc9646f3a23a9e73e827f655af075f6`.
- Test source SHA-256: `9dc7315be716b0e00506068fc6bbf6b675c3966089ebc8eef20a3f53c67acb66`.
- `verification.json` SHA-256: `705f3d7098067f4990b09daef78a1feed26b7786cb3e60c6af90909cb906c0d0`.

`verification.json` contains SHA-256 hashes for the four samples, historical outlier, helpers and test logs/XML, plus 12 synthetic resampling cases with equal expected/actual output hashes. Both evidence writers refuse to overwrite an existing report. Reports retain complete ordered IDs and the three full result pages locally; they are not intended for public publication.

## Red-green and regression results

- Red, unmodified source: **6 failed, 12 passed in 8.50 s** (`red.log`). All six failures are the expected premature SciPy import; all 12 numerical parity cases already pass.
- Green, actual patched source: **18 passed in 3.99 s**, no skips (`green.log`, `green.xml`). Fresh subprocess checks cover package/audio/worker imports, service construction + workspace reading + empty browse, same-rate processing, input validation and first real 44.1 -> 48 kHz resampling. Numerical cases compare output bytes, shape, float32 dtype and contiguity for four rate conversions and three input dtypes, with non-contiguous inputs and input nonmutation.
- Related regression: **115 passed in 322.16 s**, no skips (`related.log`, `related.xml`): `tests/test_browse_catalog_read.py`, `tests/test_primary_eligibility_service.py`, `tests/test_library_workspaces.py`, `tests/test_search_sessions.py`.
- `verify_evidence.py` rechecks stored full-result parity, source change scope, test XML, same-rate laziness and 12 synthetic resampling output hashes; `verification.json` has `passed: true`.
- Syntax compilation passes for the modified production file, new test file and both diagnostic helpers. No claim of the entire repository suite or packaged/native acceptance.

All commands source `scripts/dev-env.ps1`, set `PYTHONDONTWRITEBYTECODE=1` and `SFX_DISABLE_SEARCH_WARMUP=1`, and use `.venv/Scripts/python.exe`. Pytest basetemp/cache paths and all evidence stay on E:.

Reproduce a new candidate sample without overwriting evidence:

```powershell
. .\scripts\dev-env.ps1
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:SFX_DISABLE_SEARCH_WARMUP = '1'
.\.venv\Scripts\python.exe .cache/startup-scipy-lazy-20260910/probe.py --label after-new-unique-label --expect-scipy absent --compare-to before-1.json
```

Only run the helper when the existing isolated profile is inactive. It pins the profile location and rejects a resolved database outside that profile or a hard-linked database. Before collection this task checked the relevant running processes read-only and found no worker using the isolated profile.

## Packaged first-use handoff

`tests/test_audio_lazy_import.py::test_fresh_first_resampling_loads_scipy_and_preserves_exact_output` is the model-free 44.1 -> 48 kHz probe to reuse. It creates samples in memory, verifies SciPy was not already loaded, calls real `resample_audio`, confirms `scipy.signal` is loaded afterward and checks exact output bytes against SciPy's unchanged algorithm. `verify_evidence.py` additionally records output hashes.

There is currently no model-free worker RPC that exercises this resampler: preview and external-reference paths use FFmpeg; a successful 44.1 kHz preview is not SciPy acceptance. An isolated `start_scan` would exercise the path but also requires real CLAP inference, outside this task's scope. For model-free verification of the actual packaged executable, parent can add an explicit diagnostic CLI branch before data ownership/`DesktopService` construction that runs the probe, prints JSON hashes and exits. That branch is a proposed follow-up, not implemented or verified here, and requires inclusion in a rebuilt worker. The package must retain SciPy and its native dependencies despite the delayed import.

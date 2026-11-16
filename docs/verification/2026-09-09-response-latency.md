# Response-latency optimization — verified and selected

## Baseline

Isolated real-corpus profile: `.cache/response-latency-20260909`, copied via read-only SQLite backups from the previous acceptance profile. All tests use owned E-drive data; original installation and indexes are untouched.

`scripts/profile_search_latency.py` runs seven searches at the UI's 200-row page size, retains all 141638 eligible results, records stage timings and top50 identities/scores, then profiles one extra warm query. Instrumented cProfile durations are not used as latency comparisons.

Before (`before.json`): initial armor8.626s; unseen English1.625s; initial Chinese spider6.833s; unseen long FPS Chinese3.418s; repeated armor1.281s/spider1.256s/FPS1.257s. Typical per-query semantic-text revision scan0.73–0.78s, primary eligibility0.20–0.24s. First model verification/construction3.207s, first eligibility2.425s. Timing is host-load-sensitive and not a GUI frame-rate measurement.

## Root causes and scope

- Every hybrid query reread157738 material proofs and the entire persistent text-cache proof table, even when no material changed.
- A coarse SQLite data_version cache was prototyped, measured, and removed: background search-history commits invalidate it. The delivered approach must use a material-scoped revision with verified canonical schema8 triggers, observed inside the query's pinned read transaction.
- Primary eligibility repeatedly reads all per-asset revisions; cache identical candidate sets only under the same trusted material revision, with bounded memory and old-snapshot isolation.
- Chinese native-beam normalization iterated millions of NumPy scalar values in Python. The conservative optimization retains math.exp and sequential double addition. Independent alternating warm A/B: spider0.384493→0.289781s; long Chinese1.730485→1.253992s. Actual decoder IDs and all17680272 normalized float32 outputs were bit-identical. Evidence `.cache/beam-latency-20260909-sidecar/REPORT.md`.
- Audio preview previously converted the whole source with FFmpeg, then read it again for exact multichannel peaks. Waveform/preview changes require their own measured source-read and cancellation evidence.

## Final implementation checks

- Final parent regression: 90 passed (semantic text index, latency caches, preview staging/cancellation/identity), `.cache/response-latency-final-focused-tests.log`, exit0. Separate performance/primary/snapshot/cancellation/history group: 72 passed. Native beam and translation group: 103 passed.
- Schema8 independent regression: 480 Python and55 Rust tests passed; Python/native migration interoperability and Rust formatting passed. Commands and exact scopes are in `.cache/schema8-handoff.md`. These suites overlap; their counts must not be summed as unique coverage.
- Independent review caught a retained-byte admission race (selection plus per-row entries could exceed the cap) and a two-instance FTS snapshot race. New tests first failed, then passed. Shared cache binding, revision verification, material sync and all FTS reads now share one SQLite write-reserved transaction; rollback invalidates the optimistic snapshot and restores the last verified data version. Other connections cannot replace FTS rows halfway through a pinned search.
- External writes detected during the same index connection cause a conservative rebuild of the disposable FTS cache, including count-preserving text changes. Reopening a cache that was edited while closed still has the older content-validation gap; this pre-existing condition was reproduced and is not claimed fixed. Normal close/reopen reuses persistent FTS without reprojecting all metadata. Original catalog and source indexes remain authoritative and unchanged.
- Final source `after-review.json` retains exact top50 IDs, component/fused scores, translations and141638 counts for all7 searches. Warm0.639/0.466/0.467s; observed history flush cost explains part of host-sensitive variation versus the earlier0.36–0.48s run.

## Packaged real-corpus and network preview checks

Candidate `portable-candidates/response-latency-20260909-1925/SFX Desk Personal` was rebuilt after the review fixes. The earlier1911 candidate was not selected. Frontend typecheck/Vite and offline Rust release build passed. New worker and app hashes are recorded in `.cache/response-latency-20260909/packaged-report.json`.

`scripts/verify_native_packaged.py` checks four native query controls, repeats them at200 rows, and compares five real Z-drive preview outputs. The first sandboxed invocation passed the search assertions but could not access Z; the full unsandboxed read-only-source rerun passed and exited0. Evidence `.cache/response-latency-packaged-native-access.log` and the packaged report.

Final package warm query times: armor0.464s, English control0.507s, longFPS0.511s, spider0.727s. All repeat top50 fields and full141638 result counts are exact. First process armor6.773s; first English1.126s; first longChinese including translator startup5.540s; unseen spider1.576s. This is backend JSONL round-trip, not native GUI response/FPS and not a controlled old/new packaged A/B. Source baseline and final executable numbers must not be represented as identical measurement environments.

Five preview sample first-cache-miss times: 1.98s mono0.564s; 20.44s stereo0.819s; 122.75s mono1.763s; 78.07s four-channel2.819s; 5.88s AIFF0.840s. Their repeated times range0.043–0.294s. Original waveform arrays, every channel's peaks, durations, source identities, decoded proxy PCM SHA256/rate/frame count and source SHA256 are exact against the pre-change evidence. No private partial files remain. Source hashes are read only; no OS/SMB cache flush was performed.

Remote sources up to64MiB are read once into a private E-drive temporary file before both decoders use it. Local/large/low-space cases bypass staging, and warm preview caches remain reusable. The90MB four-channel sample intentionally bypasses staging because an earlier paired run regressed. This is not a guaranteed improvement for every file/network state. Full audit: `.cache/preview-latency-20260909/REPORT.md`. The existing MP3-duration mismatch for catalog135681 is unchanged and was not hidden by a relaxed duration tolerance.

## Publication and rollback

Broad frozen-worker regression passed, exit0: `reports/packaged-worker-2026-09-09-193201.json`, command log `.cache/response-latency-packaged-regression-final.log`. This covers isolated scan/CLAP/UCS, scheduling/cancellation, exact preview/clip samples, reference inputs, organization/backup/restore, and model-free saved-tree restart. It does not control the desktop or DAW.

Schema7→8 rehearsal on a real-corpus isolated copy passed with all tracked catalog/personal-record counts unchanged; `.cache/latency-upgrade-rehearsal-1924/backup-schema7.receipt.json`. The upgrade helper also acquires existing desktop+worker ownership leases. A live-owner refusal test created no backup, and a subsequent unlocked schema7→8 rehearsal passed in `.cache/latency-upgrade-small-1933`.

Actual profile migrated only after these gates. Backup: `personal-data/backups/response-latency-20260909-1933/app-schema7.sqlite3`; receipt alongside it as `app-schema7.receipt.json`. The read-only SQLite backup passed integrity_check before initialize. **The actual profile contains newer data than the benchmark snapshot**:157774 audio files/details,157554 vector rows,4 vector generations,8 legacy history rows and13 user-history rows. All tracked counts before/after migration are identical; no imported data was recopied or removed. This backup covers app.sqlite3, not source audio, vectors or every sidecar database.

The final frozen worker also opened the actual profile, returned health with157774 files/157554 vectors and the intended E-drive data/model roots, then exited0 without issuing a search or preview. Evidence `.cache/response-latency-20260909/actual-profile-health.json`. Its history outbox reports0 pending and1 failed record; that existing queue condition was not repaired in this performance task.

`Start-SFX-Desk.cmd:3` now selects the1925 package. App SHA256 `b7fa7aaeeed7611a5c58e97d351d07fa079147cf2b0a040bd1092268fb6bbcdd`; worker SHA256 `d1d29a988b67932fa6e1e530511a16251e357f5c133c3c9fdf730781c97c1e7a`. `data-location.json` retains `personal-data/default`. Original D-drive installation/index and source audio remain untouched;1911 and1810 candidates are retained but not selected. No app window was automatically opened.

Rollback is not merely a launcher change: old1810 rejects schema8. Close the personal app/worker, preserve the then-current app database and sidecars, and restore the schema7 app backup consistently before selecting1810. Restoring this backup would roll back app-record changes made after the backup; do not discard those without review. No rollback was performed.

The broad frozen-worker verifier initially stopped at its obsolete pre-native-beam `Armor.` punctuation expectation. A separate three-query old1810/new1925 frozen-worker comparison confirmed both already return `Armor`, `Dogs barking far away`, and `The spiders are firing`, exactly. `.cache/translation-compat-1925/report.json` preserves that evidence. The verifier was updated to the proven existing native contract (and now asserts the spider translation), not relaxed to accept arbitrary strings. Schema-head assertion was also advanced7→8. Production translation was not changed to satisfy this stale verifier.

## Follow-up original-latency comparison

User asks why SoundSeeker appears virtually immediate. Current read-only process check (PID43996) confirms original loads ONNX Runtime, CUDA provider, cuBLAS and cuDNN from its existing AppData GPU runtime. Nothing was installed on C. Existing isolated same-model ONNX traces were read again: CPU model_run123–129ms across seven runs; native-runtime CUDA first run155ms, subsequent runs6.2–8.9ms. These are earlier isolated model-only runs, not today's original UI timings, and show why warm acceleration matters but do not quantify the entire latency gap.

Recovered original path: query preparation/translation → text embedding and existing vector dot products → persisted per-library weighted BM25 (at most2000 lexical hits before normalization) → semantic/text score fusion → adaptive candidate/output filtering → result hydration. Native auxiliary vector leaves use compiled dispatched dot kernels and chunked parallel work. K1 fallback10000/cap32000 and output getter fallback2000 are documented, but actual K0/minimum arguments and every active route are not fully certified. No assertion is made that all original queries retain exactly2000 vectors or that every query uses GPU.

Personal search still retains all141638 eligible candidates in explicit-all mode, builds full stable snapshots, and checks membership; it therefore does more post-search work than a capped native response. This optimization deliberately does not hide results to improve timings. Full-query cold start, native admission parity, and GPU integration remain separate work rather than changing accuracy silently.

Current real-corpus source after-cache run (`after.json`): warm repeated armor0.404s, spider0.360s, longFPS0.481s; first-use English0.899s, first Chinese with translator load2.617s, unseen longFPS1.966s, first process search5.939s. All seven runs match baseline exact top50 IDs, raw component/fused scores, translations and full result counts. Main test jobs ran concurrently, so these are observed backend timings, not idle-host or native UI response guarantees. First-model disk-cache differences make cold-before/after comparisons non-causal.

Initial model-loading cost remains separate from warm-search speed; native UI FPS, listening, and DAW-drop acceptance are not implied by backend timings. Remaining performance work includes first-use loading, novel long Chinese queries, large/network source latency and full-result snapshot/fusion overhead. GPU parity/integration and native candidate-admission parity were not silently substituted into this cache optimization.

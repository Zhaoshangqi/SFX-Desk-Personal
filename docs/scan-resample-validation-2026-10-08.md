# Storage-aware scan resampling validation, 2026-10-08

The original resampling algorithm runs synchronously between decoding and CLAP inference. On the 240-file local SSD sample, this consumes approximately 10.6-10.9 seconds of a 35-36 second scan. The new local GPU path performs exactly the same resampling inside the existing bounded audio prefetch workers, allowing CPU preparation of following files while GPU inference processes the current audio. The resulting waveform uses the same 48000 Hz float32 samples; no precision, padding, window overlap, coverage, model or classification algorithm changes.

Automatic selection enables this only for local GPU scans with multiple window workers. UNC sources, mapped network drives, mixed/unknown storage and CPU scans retain the prior decode/resample scheduling. Source size/timestamp checks, bad-file handling, cancellation, ordered output and database ownership are unchanged. Prefetch remains limited to four files; projected resampled output above 64 MiB retains the prior fallback path.

Source regression: 281 tests pass in 35.87 seconds. Tests include bit-exact model windows at 24000/44100/48000/96000 Hz, short and multi-window audio, background thread ownership, storage/provider selection, memory bounds, corruption, source changes, cancellation, pause/resume, index reuse and partial directory discovery.

Actual CUDA local NVMe ABBA on the same 240 copied source files, with 16 window workers, 16 short-file group workers and four decode prefetch slots:

| Scheduling | Run 1 | Run 2 | Mean |
| --- | ---: | ---: | ---: |
| Inline resampling | 36.124 s | 35.163 s | 35.643 s |
| Ahead resampling | 25.300 s | 25.122 s | 25.211 s |

Elapsed time decreases 29.27%, equivalent to approximately 1.414 times throughput. The timing includes actual discovery, metadata, audio decoding, unchanged CLAP/UCS models, vector/keyword persistence and model-session initialization. It excludes process/UI startup, model hash verification and the earlier network-to-local copy. OS caches are not flushed. All vectors compare bit-for-bit; complete metadata and UCS results match. Source size/timestamp signatures are unchanged. These results do not establish search acceleration or a guaranteed completion time for a million files.

Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791429157729048700/report.json.

Rejected experiments:

- Metadata/vector overlap with 32-file batches: serial mean 59.708 s versus pipeline 65.394 s, about 9.5% slower on network sources. Four CUDA runs preserved exact output. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791428106485832500/report.json.
- Larger 128-file batches: 56.348 versus 56.674 s in one pair; 60.102 versus 63.658 s in reverse order. No stable gain, so metadata/vector overlap remains opt-in and off by default. Reports: window-ingestion-1791428574957571200 and window-ingestion-1791428706600773800 under the same isolated QA directory.
- Network resampling ahead: inline 60.370/53.249 s versus ahead 61.017/61.712 s. It moves CPU work out of the inference stage but increases audio prefetch waiting and does not improve total elapsed time. It is not enabled for network sources. Report: F:/SFX-Scan-Isolated-QA/window-ingestion-1791428906784677300/report.json.

Overlapping stage durations must not be summed; total elapsed time is the performance acceptance metric. The candidate is not deployed until packaged checks pass and the running formal application is normally closed.

Packaged validation passed: .cache/gpu-worker-qa-4ca8ad0e2a/report.json. The frozen worker uses actual CUDAExecutionProvider with TF32 disabled, indexes 96 kHz 45-second audio, skips corrupt audio without stopping, reuses existing vectors on incremental rescan, supports English semantic search and Chinese translation/search, and exits normally with code 0. Original technical metadata retains 96 kHz despite internal model resampling.

Candidate: E:/zhaoshangqi/AI/soundseeker-model-kit/portable-candidates/resample-release-20261008. Inventory matches the baseline's 344 files; only sfx-worker.exe, sfx-worker.pkg and base_library.zip differ. Package SHA256: F13882A3F2FF7D6E7192611A204C965284D3644AAF5BE6709D2AF80FF83D0E42. Models are unchanged immutable test-only hardlinks. No installer was rebuilt.

After the user confirmed normal closure, formal replacement completed at 2026-10-08 11:26:37 +08:00 in F:/SFX-Desk-Personal/app-library-controls-v31. The copied 344 files and active package hash were verified. Backups are F:/SFX-Desk-Personal/backups/scan-worker-20261008-112529 and F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker-backup-20261008-112529.

Read-only live/backup comparison retains all 5 library identities, 259530 audio files, 387042 vector mappings and every job state, total, completed and failed value. No scan was automatically started. Original audio, models and vector indexes were not modified. Desktop PID 25372 and worker PID 47060 reached ready in worker-lifecycle.jsonl at 11:26:39 +08:00. Backend startup and packaged RPC checks do not constitute native UI or formal user throughput acceptance.

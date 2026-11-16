# Metadata scan validation, 2026-10-08

The change overlaps up to four metadata preparations for network sources, including mapped network drives. Local sources remain synchronous on the scan thread. Database persistence, progress, identifiers and source validation remain ordered. Pending preparation is bounded to four files and workers are joined on cancellation or any other exit.

Final source regression: 192 tests passed in 27.52 seconds, covering native/FFmpeg metadata, concurrent scan integration, worker cleanup, transaction rollback, cancellation, incremental reuse and existing scanner behavior.

Real samples: the previous 240-file Assault Weapons PART2 network directory and its verified local copies. Tests create isolated SQLite indexes in project .cache; source file sizes and timestamps remain unchanged. Each result is compared field-by-field, including identifiers, source signatures, duration, rate, channels, description, keywords, vendor, collection, extraction receipt and component state. All comparisons pass. Each rescan reuses all 240 metadata records.

The initial local/network experiments ran concurrently. Initial local serial extraction took 30.22 seconds and initial network extraction took 49.30 seconds; these are not used to calculate the claimed speed benefit. Subsequent local measurements show no stable concurrency benefit, so local reads remain serial.

The subsequent network-only comparison has serial times 12.385, 6.850 and 12.407 seconds and parallel times 3.689, 7.696 and 4.674 seconds. Means are 10.547 and 5.353 seconds: about 49.2% less time, or 1.97 times the throughput, for this metadata ingestion stage. Individual run times vary substantially. Cached rescans range from 0.509 to 0.945 seconds serial and 0.513 to 0.916 seconds parallel. OS caches are not flushed. Independent indexes include directory discovery, metadata, technical probing and persistence, but exclude schema initialization, model loading, vectors, UCS inference, search and frontend refresh. These timings do not demonstrate a whole-scan or search acceleration.

Reports:

- .cache/metadata-benchmark-1791425701548593000/report.json (local)
- .cache/metadata-benchmark-1791425704789723600/report.json (initial network)
- .cache/metadata-benchmark-1791425968064260600/report.json (network-only repeat)

Packaged QA passed in .cache/gpu-worker-qa-96590ce695/report.json: actual CUDAExecutionProvider, TF32 disabled, 45-second audio, corrupt-file skip, incremental rescan, English semantic search and Chinese translation/search; worker exited normally with code 0. The synthetic packaged scan uses the local synchronous policy; network concurrency is covered by the real-source comparisons and source integration tests.

Formal deployment completed in F:/SFX-Desk-Personal/app-library-controls-v31 with candidate metadata-release-20261008. All 344 worker files were verified before replacement. Package SHA256: 1E1FC83E5EAA1B251BF1ACE2EA9EB025A28A685A534D5BB0B0F00C63F69F08D6. Desktop PID 45588 and worker PID 25688 reached ready on 2026-10-08. This confirms backend startup, not native UI or user audition acceptance.

Backups: F:/SFX-Desk-Personal/backups/scan-worker-20261008-102843 and F:/SFX-Desk-Personal/app-library-controls-v31/resources/worker-backup-20261008-102843. Read-only comparison with the backup retained five libraries, 259530 audio files, 387042 vector mappings and every job state/progress value. All current scan jobs were completed before deployment and remain completed; no automatic scan was started. The program directory retains the existing v31 name; no installer was rebuilt.

# Overlap metadata preparation and vector indexing

Goal: prepare metadata for following batches while the scan thread persists and indexes the current batch. One thread owns all database writes, progress and model use. The background producer walks directories and reads/prepares metadata only. A one-batch queue bounds read-ahead to three batches including the current batch. Closing signals all preparers, cancels queued work and joins the producer.

Pending-vector selection is restricted to each batch and validates each immutable generation once per scan, avoiding repeated whole-library joins. Progress totals grow during discovery; final totals become known after discovery completes. Missing-file reconciliation only occurs after complete traversal with the root still available. Partial traversal retains old availability and processes remaining indexed paths as before.

- [x] Inspect current serial phase barriers and cancellation/persistence tests.
- [x] Write ordered backpressure/cleanup tests and pipeline scan integration tests.
- [x] Implement bounded producer, prepared metadata consumption and scoped incremental index plans.
- [x] Validate metadata pipeline: 256 regression tests and eight actual CUDA runs preserved exact vectors, metadata and UCS. 32-file pipeline was 9.5% slower; 128-file scheduling also had no stable gain. Pipeline is disabled by default, with a regression guarding opt-in behavior.
- [x] Profile and test ahead-of-time resampling in the existing bounded audio prefetch. Local NVMe actual CUDA ABBA: inline 36.124/35.163 seconds; ahead 25.300/25.122 seconds (29.27% less elapsed time), all vectors/metadata/UCS exact. Network ahead has no gain and remains disabled automatically. 281 source regression tests pass, including local/network/CPU selection, output memory bounds and exact short/long windows at four rates.
- [x] Package the storage-aware default as resample-release-20261008; verify 344 worker files and actual packaged CUDA, 96 kHz 45-second audio, corrupt-file skip, incremental rescan, English and Chinese semantic search. Worker exits normally with code 0.
- [x] User confirmed normal closure; backed up and replaced the formal worker with resample-release-20261008. All 344 files and package hash verified. Desktop PID 25372 and worker PID 47060 reached ready. Read-only comparison retains all 5 library identities, 259530 audio files, 387042 vector mappings and every job state/progress value, with no automatic scan.

No change to model, precision, audio window coverage or original assets. Serial discovery is the default. Experimental metadata overlap requires SFX_SCAN_PIPELINE=1. Audio resampling uses auto by default: bounded local GPU scans only; network, mixed/unknown storage and CPU preserve the original path. SFX_SCAN_PREFETCH_RESAMPLE=0 disables the optimization, 1 forces isolated experiments. Formal deployment requires fresh evidence and backup.

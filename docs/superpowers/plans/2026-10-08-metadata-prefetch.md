# Metadata preparation concurrency

Goal: overlap four independent metadata reads for network sources within discovery batches; keep local preparation synchronous because it shows no stable benefit. Persist metadata and progress on the scan thread in original order. Bound outstanding work to four files; cancel queued work and join readers on every exit. Retain parser bounds, source change checks, snapshots and incremental reuse.

- [x] Inspect discovery and prior performance evidence: discovery already batches every 32 files and metadata writes use 16-file transactions.
- [x] Implement bounded preparation and validate first 46 relevant regression tests.
- [x] Broaden parser/scan checks: 192 tests pass. All three real-file comparisons pass ordered metadata parity and source signature checks.
- [x] Record timings and limits in docs/metadata-scan-validation-2026-10-08.md.
- [x] Build metadata-release-20261008, pass packaged CUDA/corruption/incremental/search QA, and deploy after database/program backups. Package hash, backend ready and unchanged data/progress verified; see validation report.

Benchmark serial preparation executes the original reader synchronously at consumption. Six alternating serial/four-worker runs include directory discovery, extraction, technical probing and persistence; rescan timing is measured separately. No vector/UCS inference is included, so results do not establish whole ingestion or search speed.

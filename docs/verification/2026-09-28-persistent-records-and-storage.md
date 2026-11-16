# Persistent list records and SSD experiment

## Scope

First unseen-query target remains 300–400 ms after application readiness. No approximate retrieval, altered ranking, resident process, moved source audio, or changed production profile. User explicitly selected F: for an isolated index/model test copy; this is not permission to change the formal application profile.

## Persistent record implementation

The experimental list cache now persists a versioned binary envelope of compressed JSON rows through the existing disposable SHA256-checked RestartCache. Bindings include catalog file identity, path, trusted catalog revision and schema version. Startup restores only; missing, invalid or changed caches fall back to SQL without building. The optional ingest hook builds after indexing, yields to foreground searches, preserves pause/cancel and does not fail the audio scan for an optional cache-write failure. Favorites stay live. The feature remains default-off under SFX_PREPARE_MATERIAL_RECORDS=1.

Retained allocation is bounded to 256 MiB and 500,000 rows. This is a retained-cache bound, not total peak process memory; restoring/serializing also temporarily holds the encoded payload. Per-row decompression is bounded to 4 MiB. Empty cache overhead is included in the retained budget.

- `.cache/material-persist-final-tests.log`: 28 cache/warmup tests pass, including restart without reading source rows, invalidation, malformed framing, memory bounds and default-off behavior.
- `.cache/material-persist-index-tests.log`: 33 scan/cancellation/progress regressions pass with the feature explicitly enabled.
- `.cache/material-record-preparation.json`: isolated one-time generation 43.568 seconds, 238,395 rows, 106,221,875 retained bytes.
- `.cache/cold-prepared-2d65a374/report.json`: four full retained-ranking hashes match. Restored startup readiness 1.494–1.684 seconds; first-query backend 0.457/0.877/0.494/0.751 seconds. Baselines include a 45.340-second readiness and 14.708-second first query, with 13.008 seconds in vector work; this outlier is retained and cannot be attributed to list caching. Other baseline queries are 0.544/1.332/0.556 seconds. No stable 400 ms claim or uniform cache speedup is justified.

## Physical storage verified

Read-only Windows storage queries establish:

- E: disk 0, ST2000DM008-2UB102, SATA HDD.
- F: disk 2, Samsung SSD 990 PRO 2TB, NVMe SSD.
- D: disk 1, Samsung SSD 990 PRO 2TB, NVMe SSD.

The source project and original test profile are on E:. Healthy status reported by Windows does not constitute a comprehensive hardware-health audit. No storage settings were changed.

## Copied SSD test

`scripts/measure_storage_search.py` creates a fresh direct F: test folder, copies models, backs up the isolated real SQLite catalog and text index, copies active vector matrices/ID manifests and rewrites only copied vector paths. It verifies copied vector and original/prepared-model bytes by SHA256. No audio files are copied. Model prepared bindings are recreated for the copied model paths. Full first-query model verification still applies; original copied model paths differ, so first-ever readiness is not an isolated media-only startup comparison.

Test root: `F:/SFX-Desk-Speed-Test-20260928-b4f7`. The main catalog copy has 238,395 rows. Feature flag for material caching is OFF in both storage arms; the observed SSD result does not depend on the new cache feature.

`F:/SFX-Desk-Speed-Test-20260928-b4f7/trial-6c272288/report.json`: four sequential new source processes in HDD/SSD/SSD/HDD order. Translation and text-embedding query caches use new unique paths each process. Each process waits for actual full readiness then queries four descriptions, with an immediate repeat of each. OS caches are not flushed; prior setup and failed diagnostic runs have touched these files. This is application-fresh, not machine-reboot cold. All full retained-result hashes and first-200 material-field/ID/order/score hashes match across all processes.

| Medium / trial | Service construction to ready | First-query times, four descriptions |
| --- | --- | --- |
| HDD / 1 | 1.088 s | 1696, 460, 442, 475 ms |
| SSD / 1 | 1.074 s | 437, 426, 403, 442 ms |
| SSD / 2 | 1.080 s | 436, 439, 445, 446 ms |
| HDD / 2 | 1.141 s | 728, 451, 437, 489 ms |

Descriptions: 远处的左轮手枪开火, 清晨鸟在树枝上鸣叫, 沉重的金属链拖过地板, 雨滴落在铁皮棚顶上. The first HDD request spends 1257 ms in durable history admission; second HDD trial spends 276 ms there. Corresponding SSD history stages are 4–5 ms. Most page reads are already OS-cached in this trial (10–18 ms). This supports storage as a source of long-tail writes in these samples, not proof that all latency comes from disk. SSD repeats are 175–235 ms, so unseen-query translation/encoding overhead remains.

Two preceding diagnostic attempts are retained in `.cache/storage-test-ab.log` and `.cache/storage-test-ab-repeat.log`. They aborted due to the diagnostic isolation guard racing SQLite's transient WAL deletion, not an application search failure. The guard now validates stable parent paths and transient sidecars with lstat, continuing to reject reparse points and hardlinks. `.cache/storage-sidecar-final-tests.log`: five boundary/race checks passed; no production path or ATTACH protection was disabled.

## Actual packaged worker

`.cache/ready-search-24c8917d/report.json`: existing formal v28 worker pointed only at the F: test copy, four first queries 462/458/436/441 ms, repeats 205/197/261/194 ms. Worker launch to readiness 3.631 seconds; spawn itself 10.320 ms. Normal exit code 0. All first-page material-field/ID/order/score hashes match the source HDD baseline (4/4).

This measures packaged backend response delivery, not native GUI rendering. The native GUI was neither closed, restarted nor visually accepted. It is approximately 0.44–0.46 seconds after readiness, not verified 0.3–0.4 seconds and not identical to repeat speed.

## Release decision

Formal launchers remain v28 and its E: profile is unchanged. No new release or automatic production migration is performed. The preferred next deployment experiment is a separately authorized migration of the formal search working profile to F: with E: rollback retained and a consistent stopped-application snapshot; original audio should remain in place. The new material cache stays experimental because the SSD tests achieve low page-read latency without it. Further translation/encoding and ranking work is still required for the stated 300–400 ms target.

# Effective frozen scan update acceptance

## Delivered scope

Worker-only upgrade acceptance ZIP: `releases/ingestion-effective-update-20261009/SFX-Desk-Personal-Scan-Speed-Update-20261009.zip`.

SHA256 `bd94a2032767b54d7d651602981fcd529d7b8dc1cad8753769399d5b663a908e`; size 26,202,445 bytes. ZIP CRC, payload SHA256 and manifest read-back pass. Only `_internal/base_library.zip`, `sfx-worker.exe` and `sfx-worker.pkg` differ. All 346 dependency paths match the current formal inventory, and every other file hash is identical. The archive is not a clean installer and contains no personal database, index, history or audio.

Formal deployment completed after explicit user authorization on 2026-10-09. The closed formal installation `F:/SFX-Desk-Personal/app-library-controls-v31` now contains the three qualified replacement files; all 346 worker paths were hash-verified before and after replacement. The installed worker package SHA256 is `0858fd77ad6315c8c3dcba6cfdd4cc53b992c213cd2faa43b4e738c105ec606c`.

Backup: `F:/SFX-Desk-Personal/backups/scan-speed-update-20261009-161327-4902e022`, including the three original worker files and a SQLite online backup passing quick_check. Production database SHA256 and original model manifest SHA256 remain unchanged. Preserved database counts: six libraries, 296,899 audio records and 536,075 physical vector rows.

Installed-binary health and worker-capabilities RPCs passed against a fresh isolated database; normal EOF shutdown exited zero and no worker remained. No production scan, search warmup or desktop session was started. Native UI and user full-library throughput acceptance remain outstanding. Receipt: `reports/scan-effective-deployment-20261009-161327-4902e022.json`.

## Effective solution

The installed baseline did not contain the previously source-validated/default-profile optimizations. This release combines streaming discovery/metadata preparation, bounded sixteen-way network metadata reads, four-way audio prefetch and scan-thread-owned read-only state connections in the actual frozen worker. It does not increase decode memory without bound or retain an AI process after exit.

This is a real installed-versus-candidate package improvement, not a claim that the rejected merged graph or producer pilot accelerated inference. Original models, complete audio windows, precision, per-file source guards, bad-file skipping, UCS and retrieval math remain unchanged.

## Eight complete real ingestion runs

The same 2,662 real network audio files, about 1.15 GiB, were independently ingested into fresh isolated databases in eight separate worker processes. Two orderings, ABBA and BAAB, limit first-run/cache bias. Both packages use the same original read-only model root on F SSD, avoiding different model-storage locations. No source-runtime monkeypatch or explicit scan-profile override is used. Timings cover start_scan RPC through durable save/refresh and first model initialization; worker/desktop startup, actual frontend paint and separately untimed initial source-signature enumeration are excluded. OS caches are not flushed; network/other-app load varies.

| Ordering | Baseline seconds | Candidate seconds | Mean baseline/candidate | Elapsed reduction |
| --- | --- | --- | --- | --- |
| ABBA | 97.715 / 94.088 | 63.924 / 68.526 | 95.902 / 66.225 | 30.945% |
| BAAB | 103.441 / 105.392 | 75.275 / 67.021 | 104.416 / 71.148 | 31.862% |

Combined means: 100.159 to 68.686 seconds, elapsed reduction 31.423%, throughput gain 45.821%. Every stored normalized vector matches float32 uint32 bits exactly. File IDs, descriptions, keywords, metadata and UCS/category confidence match. Each run skips the same nine malformed metadata records, writes all 2,662 vectors and UCS classifications without vector/UCS failures, preserves source size/mtime signatures and exits with code zero.

Reports:
- F:/SFX-Scan-Isolated-QA/network-package-qa-f6269a4a08/report.json
- F:/SFX-Scan-Isolated-QA/network-package-qa-71639d836a/report.json

These are repeated small-library complete-flow measurements, not a guarantee for a million-file corpus, arbitrary network storage, a native UI session or halving every library's elapsed time. User full-library testing remains outstanding.

## Safety and regression acceptance

GPU packaged profile QA: `.cache/gpu-worker-qa-92cc1b0b00/report.json`. CUDA and accepted fast audio are active. 130 synthetic 96 kHz files plus corrupt input complete; pause/resume reuses 31 already committed vectors; incremental rescan, Chinese/English search and EOF exit zero pass. The earlier invocation combining explicit serial commit-batch testing with required streaming-profile validation had incompatible harness flags; corrected default-profile QA passes without weakening product guards.

General packaged RPC acceptance: `reports/packaged-worker-2026-10-09-155818.json`, including retrieval policies, paging/history/scopes, reference preview, organization, backup/restore, rendering and sample-exact clipping. This is not native visual, listening or OS drag/drop acceptance.

109 focused source/tooling tests pass. The build completed successfully in approximately 216 seconds. New archive qualification rejects failed/non-repeatable packaged speed results, non-identical vectors/metadata/UCS, nonzero exits, unsupported dependency changes and an unmatched installed baseline. Both ABBA and BAAB evidence and packaged pause/resume acceptance are mandatory before ZIP creation.

## Further pilot rejected

New bounded ahead-inference producer preserves original independent GPU calls while overlapping foreground UCS/source checks and commits. Unit coverage verifies ordered errors/skips, one owner, one pending batch, cancellation drain and fatal error propagation. It is investigation tooling only, not included in the worker.

Four full local runs on 240 mixed files: serial 23.263/20.990 s; ahead 21.248/21.082 s. The apparent mean improvement is dominated by a colder initial serial run, and the final serial run is faster than either candidate. Do not promote this as a stable local gain.

Four full network runs on the same 2,662 files: serial 59.343/64.376 s; ahead 61.462/66.136 s. Mean 61.859 to 63.799 s, 3.136% slower. Vector/metadata/UCS outputs and source signatures remain exact. Reject the ahead producer rather than shipping a regression.

Pilot reports: F:/SFX-Scan-Isolated-QA/window-ingestion-1791530807906247100/report.json and window-ingestion-1791530920427190300/report.json. The previously rejected merged-window execution graph remains disabled and excluded as well.

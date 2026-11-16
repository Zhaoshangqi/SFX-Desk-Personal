# Epic Stock network ingestion headroom

## Scope and original observation

Production Epic Stock completed 37369 new vectors/UCS classifications from library creation 2026-10-09 10:07:46 to completion 10:53:43 (UTC+08): 2756.83066 seconds, 13.555 files/second. The elapsed interval includes discovery and metadata, not just inference. Source audio is on the UNC audio share. The library contains ~71.13 GiB, 33682 files <=10 seconds and ~232785 seconds of audio. This observation is not replaced by a projected optimized full-library result.

User approves bounded network read/metadata/inference overlap first, then investigation of genuinely batched model execution if insufficient. Preserve unchanged original weights/float32, full windows, raw-bit vectors, UCS and embedded text. All new timing databases are isolated; original audio/models and formal catalog are read-only.

## Full-ingestion experiments

The existing full-ingestion benchmark now supports explicit recursive source directories and per-run metadata concurrency. It performs actual discovery, metadata, SoundFile/FFmpeg decode, unchanged CLAP, UCS, durable vector/keyword writes and maintenance, with fresh isolated databases. It excludes desktop/process startup, frontend refresh and separately measured model-hash verification. OS caches are not cleared. Stage timings overlap and must not be added as elapsed time.

On the 185-file Jimmy voice directory, serial/stream ABBA gives 6.834/3.832 versus 3.896/3.811 seconds. On the 226-file Basement_Misc directory, stream/serial/serial/stream gives 11.533/5.355/5.228/5.097 seconds. Initial untouched-directory reads/startup are much slower, while warm-cache stream alone has no large stable advantage. Do not infer a complete-library halving from those small tests.

Larger Household Source: 2662 files, ~1.15 GiB. Four full runs each, unchanged source signatures and all vectors compared as uint32 bits against baseline. Metadata/UCS and IDs are identical. All 2662 vectors and classifications are written on every run; zero vector/UCS failures. The same nine malformed metadata files fail metadata extraction in all configurations and still receive audio vectors/UCS, rather than being discarded or pausing the scan.

| Configuration | Complete elapsed seconds | Mean seconds | Interpretation |
| --- | --- | ---: | --- |
| Serial, metadata4, decode4, automatic resample (ABBA baseline) | 117.814 / 82.917 | 100.365 | First baseline has higher network/cache startup cost |
| Stream, metadata16, decode4, automatic resample | 71.833 / 62.314 | 67.073 | Mean throughput +49.64%, elapsed -33.17%, not cache-independent proof |
| Serial, metadata4, decode4, automatic resample (reverse baseline) | 83.243 / 109.597 | 96.420 | Network/system variance remains present |
| Stream, metadata16, decode16, ahead resample | 57.011 / 75.545 | 66.278 | Mean throughput +45.48%, elapsed -31.26%; not 50% elapsed reduction |

Reports: F:/SFX-Scan-Isolated-QA/window-ingestion-1791515878299024700/report.json and window-ingestion-1791516408668925000/report.json. Earlier small reports: window-ingestion-1791515646254099300 and window-ingestion-1791515688131558200. Workspace summary: .cache/network-headroom-summary-20261009.json. An initial source benchmark did not have the accepted fast-audio artifact root and correctly failed its acceptance assertion; it is not included in the claimed timings. Repaired the read-only artifact binding, not the production graph.

The two tested stream candidates have similar average elapsed time across separate experiments. This is not a controlled proof that sixteen audio readers outperform four. Enlarging decode queue/ahead resampling has no stable additional large gain so far; it must remain explicitly selectable, not an unlimited or universal default. The conservative candidate is metadata16 with stream scheduling and existing decode4; more formats, fresh libraries and large-tree tests remain production acceptance gates.

## Implemented bounded candidate controls

MetadataPrefetch accepts explicit 1-16 workers; network metadata policy supports SFX_SCAN_METADATA_WORKERS=4/8/16 with invalid input safely reverting to four. Local metadata policy stays serial. AudioPrefetch accepts explicit depth1-16; SFX_SCAN_AUDIO_PREFETCH_DEPTH=2/4/8/16 selects a bounded default, while explicit API depth takes precedence and invalid environment values preserve the old provider-derived default. Original per-file size/duration/decoded-memory guards, cooperative cancellation, skipped-file ordering and source-change checks remain intact. Sixteen slots can retain roughly 1 GiB decoded data in the worst case, versus four slots roughly 256 MiB; no unlimited read-ahead.

No environment is set globally and no production worker/config is overwritten in this phase. Without explicit controls, default network metadata4, decode4/two and opt-in stream scheduling remain unchanged. A candidate profile in a separately started updated worker can select SFX_SCAN_PIPELINE=1, SFX_SCAN_METADATA_WORKERS=16 and SFX_SCAN_AUDIO_PREFETCH_DEPTH=4; optional ahead resampling/decode16 is an experimental extension, not the proven source of the main gain. Packaged-worker correctness and native full-library throughput are separate from these source-level full-ingestion tests.

## Remaining model batching boundary

Read-only original ONNX inspection confirms waveform [1,480000], audio_embedding [1,512], and 117 Reshape/Expand operations consuming fixed initializer shapes. Examples include [1,96,4096], [1,4096,96] and attention windows [64,64,96]. True multi-window batching cannot safely be enabled by only editing the input dimension. It requires propagating batch semantics through reshape/attention paths, retaining all original weights and float32, and verifying every stored normalized vector against the original path. Floating arithmetic/kernel changes may fail raw-bit acceptance; speed is not sufficient. No transformed batch model or approximate path is shipped. Diagnostic: .cache/audio-batch-feasibility-20261009.json.

The complete real 37369-file batch has not been rerun under the candidate. Neither 23-minute whole-library completion nor a stable 24-hour two-million-file result is established. The target of halving elapsed time remains unmet; the measured smaller full-ingestion trials are a meaningful candidate improvement, not a universal guarantee.

## Final correctness acceptance

141 relevant regressions pass in 576.04 seconds: audio/metadata bounded prefetch, explicit opt-in controls, complete-window/source-change parity, pipeline, short-file groups, durable commits, pause/cancel, progress and checkpoint behavior. New controls had expected red tests before implementation. Sixteen-prefetch testing explicitly proves the initial queue starts at most sixteen files, preserves order, cancels cooperatively and joins workers. Source-level tests are not packaged-worker/native UI acceptance.

Additional read-only comparison confirms all 2662 active baseline vectors exactly match the bytes in the production library just scanned. Retired generation mappings must be excluded as actual retrieval does; an initial diagnostic count included retained historical mappings and was corrected, not a production data defect. Report: .cache/network-formal-parity-20261009.json. Production still has six libraries and296899 audio files, all five jobs complete, and worker package SHA4830a92fcd395ab30d8b8d71f88da41a5a57abee9100bd001bcbaa03c78d0327 (the accepted earlier release). Physical vector_rows includes retired mappings and must not be advertised as distinct new embeddings. Formal worker/model/index files are not replaced or cleared. No scan is automatically started. Shipping this new source candidate requires packaging, actual packaged profile QA and normal-close deployment separately.

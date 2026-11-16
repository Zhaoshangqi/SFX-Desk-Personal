# Scan mixing and locality measurements

## Scope

Source-only change. Formal F: v31 is unchanged. CLAP windows, precision, resampling, vector aggregation, UCS classification and search semantics are unchanged.

The mono/stereo fast path replaces generic axis reduction with float32 operations in the same reduction order. The initial addition of positive zero preserves reduction signed-zero behavior; multiplying stereo sums by 0.5 preserves the original division by two. Other channel counts keep the original reduction. Output never aliases input.

## Measurements

RAM-only 60-second 48 kHz stereo float32 input, ten mixes per measurement, alternating methods:

- Generic: 23.291 / 22.833 / 23.870 ms.
- Fast: 6.371 / 6.063 / 5.902 ms.
- This is approximately 3.7x faster mixing, not faster complete ingestion.

Real ingestion uses 240 unchanged files in Assault Weapons PART2, fresh isolated databases, CUDA with TF32 disabled, group4 pipeline for both methods. Model verification is separately reported; process/UI startup and frontend refresh are excluded. Filesystem caches were not flushed.

Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790668703464197300/report.json`

| Method | Complete ingestion seconds |
| --- | ---: |
| Generic first | 109.396 |
| Fast | 110.116 |
| Fast repeat | 106.826 |
| Generic last | 106.184 |

The first generic run overlapped CPU regression tests and is not a clean performance baseline. Even compared with the uncontended final baseline, neither fast run improves overall throughput. Retain only as an exact lower-CPU mixing optimization; do not promote it as a scan-speed gain. All stored vectors, UCS labels/confidences, descriptions and keywords compare exactly; source size/mtime signatures are unchanged.

Separate path-order experiment: ID/path/path/ID took 101.766 / 98.573 / 102.857 / 103.544 seconds. No consistent gain: production ordering remains unchanged. Report: `F:/SFX-Scan-Isolated-QA/window-ingestion-1790668037975270200/report.json`.

## Validation

Regression-first tests failed on the generic common-channel reduction before implementation. Coverage includes mono/stereo/multichannel samples, signed zero, non-finite values, subnormal and arbitrary float32 bit patterns, contiguous output, read-only source and no source aliasing. Real ingestion performs exact vector comparisons, not tolerance comparisons.

Full-flow timings are the acceptance criterion for further throughput claims. Decode, prefetch wait, resampling and inference counters overlap and must not be summed.

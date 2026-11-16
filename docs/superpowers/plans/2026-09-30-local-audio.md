# Local-source storage comparison

- [x] Copy 240 files to F:/SFX-Scan-Isolated-QA/local-audio-1790734927973304700/audio; verify SHA256 and source signatures. Copy plus verification: 56.781 seconds. Resume revalidates local hashes and source timestamps without recopying.
- [x] Network/local/local/network: 64.985/42.641/42.535/84.518 seconds. All vectors/UCS/metadata match after canonicalizing mapped-drive roots to UNC. Source signatures unchanged.
- [x] Local sixteen-window runs: 35.041/34.103 seconds, exact parity with four-worker reference. Benchmark-only settings; no deployment.
- [x] Document all timings, retained copy location, cache/startup scope and copy overhead in docs/local-audio-comparison-2026-09-30.md. Original source and formal libraries unchanged; copies retained.

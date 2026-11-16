# True audio batch pilot

**Goal:** Test true batch 2/4 without changing production, precision or complete audio coverage.

**Architecture:** Clone only waveform-dependent reshape/expand shape inputs. Retain all original initializers byte-for-byte, positional bias shapes and operation ordering. Keep artifacts and verification reports isolated. Compare raw float32 bits, not allclose. Current formal scan read-only check finds no active worker. Other GPU activity is recorded, not stopped.

**Approval:** User approved the previously presented research route. No installs, production package replacement, database writes or source-audio edits. Existing model and accepted fast graph are baseline references.

## Execution

- [x] Failing tests for shape dependency, cloning, immutable initializers, batch rejection, raw-bit parity and profiling scope.
- [x] Implement preparation/verification tooling: 11 CPU tests pass; isolated batch2/4 graphs each clone 100 waveform-dependent shape targets, retaining all original initializers.
- [x] Profile accepted graph; true batch2/4, weighted-matrix hybrid and fused reduction-shape hybrids tested on 10 complete real files/30 windows plus synthetic/padding cases. All rejected for changed raw vector bits. An optimized single-batch BiasSoftmax attribute also required rebinding before semantic comparison.
- [x] Unchanged-graph pinned double-buffer tested; exact outputs and cancel/re-entry match, but slower than current16-way calls. Async-provider variant additionally fails native teardown; rejected. Default synchronous variant exits cleanly. No production dependency change.
- [x] Rejections and evidence recorded in docs/scan-batch-transfer-pilot-2026-10-09.md. Full-ingestion/frozen integration deferred because no candidate passes both parity and speed. TensorRT-RTX compatible-runtime and legacy-shape multi-branch capture remain explicitly deferred separate experiments.22 new CPU tests and58 GPU-runtime regressions pass. Formal worker hash unchanged.

**Verification:** CPU `.venv/Scripts/python.exe -m pytest tests/test_audio_batch_pilot.py -q`; prepare with CPU inspection environment; verify with `.venv-gpu/Scripts/python.exe scripts/audio_batch_pilot.py verify --root .cache/audio-batch-pilot-20261009`. Refuse active production scan. Keep source size/mtime signatures and model hashes unchanged. TF32 disabled. No speed claim if outputs differ.

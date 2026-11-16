# GPU component delivery

## Scope

User-authorized cooperative scan pause and independent E-drive GPU candidate, no system driver change, no automatic production scan resume. Existing CPU launcher and package remain unchanged. The active job reached paused with 3484 of 8544 pending-vector entries completed at the pause receipt.

## Compatibility and accuracy

RTX3060 12GiB, driver560.94. ONNX Runtime GPU1.23.2/CUDA12 and cuDNN9.5.1.17, based on https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html . Default newest cuDNN9.26 failed convolution initialization on this driver; this failed experiment is preserved in .cache/gpu-audio-cuda-compat.log predecessor .cache/gpu-audio-cuda.log. No driver update attempted.

GPU TF32 must be disabled for the audio encoder. Initial default-TF32 output cosine versus existing CPU was only0.901767. With use_tf32=0, the synthetic-audio cosine is0.99999994. This is a synthetic sample, not a full-library accuracy guarantee. Text remains on CPU by default; explicit provider requests still apply. GPU package uses a different ORT version from CPU1.29, so tested text embeddings have small differences (cosines approximately0.99998); no claim of identical full ranking.

Three warmed synthetic-audio encodes: CPU1.29 0.133/0.124/0.130 seconds; GPU1.23.2 FP32 0.037/0.043/0.042 seconds. Actual CUDA profile:2512 CUDA nodes,8 CPU nodes. This measures encoding only, not network traversal/metadata speed.

## Delivery progress

Source smoke:28 CPU-component/frozen-audio tests passed; GPU-environment real-model/runtime regression8 passed before the cache-location addition. CUDA cache is now redirected under the selected application data directory. GPU DLLs are loaded from the candidate's own gpu-libs, not original SoundSeeker installations. Runtime reports actual audio providers to stderr.

Packaged worker acceptance passed: `.cache/gpu-worker-qa-a5514790cc/report.json`, exit0, two vectors and two UCS writes, semantic search returned both synthetic files. Worker log confirms actual CUDA provider and disabled TF32. No real source library was scanned by QA. Candidate worker SHA256:285A9572A0C733F90B422DFECED064CFA9EE06E29377F98E827914BDBED66425.

Packaging exposed missing SQL resources in the new isolated build environment; build script now explicitly includes SQL/JSON files, not just import-based collection. Two further verification harness errors (missing empty database bootstrap and protocol version) were corrected without loosening assertions. Final smoke log: `.cache/gpu-packaged-acceptance.log`.

Separate entry: Start-SFX-Desk-GPU.cmd, candidate portable-candidates/gpu-audio-20260914-v1/SFX Desk Personal. Existing CPU launcher unchanged; do not run both against the same profile. This is a local profile-bound GPU candidate, not a clean portable ZIP or other-machine certification.

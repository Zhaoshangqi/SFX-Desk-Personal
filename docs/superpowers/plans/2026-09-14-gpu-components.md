# GPU components for local scanning

Approved: pause the active scan, add an E-drive GPU-enabled independent candidate; no driver installation, no replacement of the CPU package, no automatic resume of production scans.

- Completed: cooperative pause of job 2912f475-d346-4830-ac93-844e95503645 confirmed paused (3484/8544 pending-vector work completed at pause).
- Completed: pinned CUDA12-compatible ONNX Runtime GPU1.23.2 and NVIDIA runtime wheels in isolated E-drive environment. cuDNN9.5.1.17 validated; no driver change.
- Completed: bundle local DLL loading, CPU text default, GPU cache redirected to owned data/cache/cuda. CUDA audio profiling confirmed; TF32 disabled after numerical regression was detected.
- Completed: independent GPU candidate and packaged worker verified with synthetic audio, vector/UCS writes and semantic search. Actual CUDA providers logged, exit0. Separate GPU launcher added; CPU launcher unchanged, no production scan resumed.

Source: https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html (CUDA12/cuDNN9 version compatibility, local DLL preloading).

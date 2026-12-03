# SFX Desk Personal 0.1.35 for Windows x64

## Complete offline GPU installer

Download the Setup EXE and **all** matching Setup BIN files from the same release. Put them together in a local folder, verify the SHA-256 listing, then run the EXE. Choose a new directory on a fixed local data drive such as D: or E:, not a junction or network drive. The installer rejects an existing `data` directory or `data-location.json` to protect existing catalogs.

The package contains the application, Python worker, CUDA/cuDNN libraries, ONNX models, FFmpeg, WebView2 Fixed Runtime, and applicable license notes. It does not contain your audio libraries, indexes, profiles, history, licenses for third-party apps, or import caches. A compatible NVIDIA driver is still required for CUDA. The files are for personal use in the private repository; verify model permissions before any external redistribution.

## Changes

- Inline duration and format filters, such as `metal dur:<2s type:wav`, with scoped-query optimizations.
- Shared source-path lookup for audition, file reveal, export, and native file transfer. It honors registered path mappings without rewriting the catalog.
- Quick search window, optional Windows global shortcut, pinned queries, and native drag.
- A/B/C audition, playback-only level matching, and local role-based selection notes.
- Read-only library health checks, duplicate verification, mapping preview, and worker diagnostics export.
- Clean GPU worker packaging avoids redundant CUDA DLL copies and unused Torch DLLs.

On the separate portable installation, the first run creates its own `data` directory beside the application. Imported audio is not copied automatically. REAPER's actual cross-window drop, save, and reopen remain a manual acceptance check; Windows drag data alone does not establish that the DAW saved the item.

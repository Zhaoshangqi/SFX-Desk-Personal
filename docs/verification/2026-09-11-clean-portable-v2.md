# Clean portable v2 delivery

## Scope

Rebuild the latest source including startup-first-page acceleration as a Windows x64 personal-use clean package. Do not copy personal databases, search history, workspace settings, audio or data-location bindings. Preserve the daily launcher and existing releases. All build, archive and QA files stay on E.

## Progress

- Completed: clean portable-distribution build from latest source; EXE SHA256 704F3BE628EAD4B9E887A2FFB30635D0B02C18770D44A415BBDE97EBB0EC1739.
- Completed: allowlisted package assembly, manifest and ZIP verification: 560 archive members, new clean-v2 ZIP and SHA256 receipt.
- Completed: isolated fresh-profile scan, vector/UCS, semantic search, waveform/region playback and relocation verification. Native verifier exit 0; both runs passed and deliveredPackageStillClean=true.

## Evidence

ZIP: `releases/SFX-Desk-Personal-20260911-win-x64-clean-v2.zip`, 1163386472 bytes. SHA256: `f849847028f72108ce95119f317f8162d9413e5c252167630bd9a965d24b813e`.

Build/package/native logs: `.cache/clean-startup-v2-{build,package,native}.log`.

Native report: `E:/zhaoshangqi/AI/sfx-clean-portable-qa-20260911-13f64361c371/report.json`.

Verified fresh empty data/history; two synthetic audio files scanned with description/keywords, two CLAP vectors and two UCS writes; Chinese translation and semantic search; stereo waveform, region export and muted native playback/pause; moved entire test directory and verified reuse without rescanning. Source hashes unchanged. Packaged Python, VC runtime, models, FFmpeg and fixed WebView2 paths checked despite poisoned development environment. Test processes cleaned up. Daily launcher remains on startup-first-page-20260911-v1; prior release untouched.

## Boundaries

The included models and bundled components retain their existing license notices. This is a personal-use delivery, not public distribution authorization. Native verification runs on this Windows host with a fresh application profile and intentionally invalid development-path environment variables; it is not a separate computer or clean-VM certification. Synthetic audio only, hidden/muted QA, owned-process cleanup. New installs intentionally start empty and must scan their own audio libraries.

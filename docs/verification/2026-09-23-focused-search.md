# Focused-search repair candidate

## Implemented

Fresh UI searches use explicit `focused` policy: existing documented automatic threshold, then top 2000 after personalization and before display sorting/identity capture/full snapshot. Explicit all, old auto/manual and omitted legacy policies retain their prior meanings. Keyword and empty browsing remain uncapped. Diagnostics expose the pre-limit match count and result limit. This is not claimed to reproduce the unknown SoundSeeker threshold formula.

Translation initialization now has its own startup lane rather than waiting behind CLAP text setup. Cached query translations are read before the model initialization lock: an independent test reproduced a cached request blocked by background initialization, then passed after moving the cache lookup. Missing or invalid caches still take the checked initialization path.

## Regression evidence

- `.cache/v17-focused-red.log`: missing new policy helper before implementation.
- `.cache/v17-policy.log`: 142 passed; legacy policy behaviors retained.
- `.cache/v17-backend.log`: 207 passed, policy, integration, startup lanes and warmup.
- `.cache/v17-warm-red.log`: translation could not start behind a blocked text model.
- `.cache/v17-lock-red.log`: cached translation blocked by initialization lock.
- `.cache/v17-lock-green.log`: 10 passed, cache lock and warmup.
- UI initial suite: 33 passed / 7 failed, including two intentionally changed defaults and timeouts. Updated default assertion and made the legacy-restoration fixture explicitly request all.
- `.cache/v17-ui-rerun.log`: 25 passed / 1 timeout; that same internal/external reference pair passed isolated, 2 passed (`.cache/v17-ui-isolated.log`). No timeout budget increased. This is not a blanket all-UI-pass claim.
- `.cache/v17-ui-build.log`: TypeScript and Vite build passed.

## Actual Chinese measurements

Isolated 238k fixture, actual model paths, service call timing, no UI paint/IPC acceptance. These runs share OS/file and profile caches; they are not an A/B cold-start speedup proof.

- `.cache/chinese-focused-2e5044e1/report.json`: first initial test left revolver query at about 39 seconds; cold vectors accounted for 24 seconds. This slow sample is retained. It must not be hidden behind later warm timings.
- `.cache/chinese-focused-504454a9/report.json`: fresh process on reused profile, left revolver query 7.29 seconds; 5.18 seconds in translation despite an existing cached translation, exposing the lock issue.
- `.cache/chinese-focused-7d63f81e/report.json`: after lock fix, another fresh process on the reused profile: left revolver 3.75 seconds / 431 results, bow 0.66 seconds / 2000 results, spider-web launch 0.64 seconds / 852 results. Translation 7.5 milliseconds for the first query. These are cached-profile measurements, NOT universal cold query timings.

Raw first result filenames are in the reports. Bow and spider-web examples match the displayed leading reference filenames, but no complete original ranking parity claim is made.

## Release gate

Production v16 has not been restarted or its data modified. New `focused` history is not understood by v16, so keeping the old executable alone is not a guaranteed data-compatible rollback after using v17. Complete cold-OS/native-UI latency acceptance remains outstanding; do not announce universal second-level search. Readiness status was subsequently corrected as described below.

## Fresh verification root cause and additional repair

`.cache/chinese-focused-4cdf0a8e/report.json` uses fresh translation/verification caches: first query 32.36 seconds, translation stage 31.06 seconds. This invalidated any attempt to present the repeated-profile timings as cold acceptance.

`seed_packaged_model_verification.py` now performs real model SHA256 verification at the final candidate location and records the existing exact file-identity-bound cache keys in `resources/models/verified-installation.json`. Runtime uses this read-only seed only when the full binding matches; path/file identity/size/timestamps/manifest changes miss and fall back to verification. Missing, malformed and bad-payload seeds also miss. No blanket skip-verification flag was added. This is a local cache with the same trust boundary as existing restart caches, not a cryptographic publisher signature. A moved/copied package on another computer must reverify once.

`.cache/v17-seed-green.log`: 5 passed (including file mutation, malformed seed, bad checksum, writable primary fallback, and model restart tests). The normal candidate build script generates this seed after copying models. Manual GPU packaging also generates it at its final location.

`.cache/chinese-focused-7a9659f7/report.json`: fresh translation/verification caches, new model path and valid installation seed. Left revolver 4.56 seconds (translation 2.02 seconds, encoding 1.32 seconds); bow 1.92 seconds; spider-web launch 1.73 seconds. All model files and OS pages may already be cached by verification, so this is fresh application/model-path testing, not a cold-OS power-on benchmark. First query still costs seconds, not instant readiness.

The UI now exposes incomplete warmup and no longer says “完整检索正常” solely from ANN preview status. `.cache/v17-ui-default-final.log`: 5 tests passed, including this status and fresh focused defaults. It does not queue/defer queries until every warmup stage is complete; an immediate uncached query can still wait for initialization.

## Final package

- Final backend regression after seed integration: `.cache/v17-final-regression.log`, 36 passed. Focused saved-history restoration: `.cache/v17-focused-restore.log`, 1 passed.
- Final source parity: `.cache/v17-final-package-parity.log`, 22 modules, including the exact `model_restart` and `retrieval_policy` code.
- Packaged progressive/exact/explicit-focused protocol: `.cache/progressive-package-qa-16e3949e4a/report.json`, passed and exit 0. Random-audio focused fixture legitimately returns zero and does not fill results.
- Packaged actual GPU scan, corrupt audio skip and semantic search: `.cache/gpu-worker-qa-6a4899db8f/report.json`, passed and exit 0.
- An earlier staging attempt copied before worker collection finished and failed on missing executable; it was never promoted. Final staging was performed after the successful build and all final gates rerun.
- Official launchers target `portable-candidates/focused-search-20260923-v17/SFX Desk Personal`. Manifest and old launcher copies: `.cache/v17-release`, 380 files. Data-location SHA256 unchanged.
- Desktop SHA256: `685435DE7CCA859890617E3ACA398869EF3E5B534108C3001A1BF41E6EB0FB80`.
- Worker SHA256: `E65D48925C4AF169CB93970BF2494817F680C25744A123028068EF73BBDD0E8F`.

The installation verification seed is tied to the candidate's final file identities. Moving or copying the package invalidates those hits and intentionally requires re-verification. Existing original SoundSeeker files, source audio and production indexes remain unchanged.

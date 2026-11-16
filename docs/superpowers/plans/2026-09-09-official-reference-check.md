# Approved isolated official-reference verification

User explicitly approves E-drive isolated reference dependencies after the spider-query diagnosis. Preserve the existing .venv,1418 portable package, personal profile, original installation and indexes. Keep the launcher unchanged until the separate candidate passes frozen-worker and existing-index acceptance, then point it to that candidate without launching the desktop. Reuse the existing E Python/Torch and copied weight files read-only. Dependency wheels, environment, upstream configuration/tokenizer reference assets, temporary files and reports stay on E; no new model weights, runtime-account credentials or original execution.

| Step | Status | Verification |
|---|---|---|
| Create isolated reference environment | completed |6 pinned packages installed in separate E venv; existing E Torch reused read-only. Only six pinned upstream config/tokenizer files downloaded, no model weights|
| Compare tokenizer and model outputs | completed |HF encoder error<=1.79e-6 and decoder<=1.91e-5; same beam4 outputs for spider/FPS. Raw tokenizer comparison finds12/62 source-ID differences; canonical piece mapping fixes all62, including common SFX words. All66 CLAP input-ID/mask comparisons match|
| Trace discrepancies through search | completed |9 same-vector before/after cases: dog query changes from train leader to dog-barking leader; spider/FPS remain unchanged. Canonical IDs recover represented pieces and correctly use unknown1 for truly absent pieces, never EOS0|
| Fix proven defects and verify | completed |181 focused Python tests,5 frontend tests,62 product token-contract controls,independent review,release build,frozen-worker acceptance and157738-file/157518-vector reuse pass. Launcher selects1530;1418 remains intact. See verification report for scope and unresolved parity|

No new agent delegation is necessary for the immediate dependent environment/reference work. Use the existing diagnostic corpus; do not add guessed prompts or fit the screenshot's scores/result count.

Final bounded code review was performed after the dependent reference work. This plan completes the approved reference check and the proven vocabulary-ID fix, not the broader original-ranking parity or desktop-performance acceptance. Spider/FPS and English native-ranking discrepancies remain open. Evidence: `docs/verification/2026-09-09-official-reference-check.md`.

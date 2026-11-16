# Search parity root-cause repair

Acceptance: explain and reproduce the actual difference for the supplied spider/armor/FPS controls, then verify a targeted repair. Do not treat generic tokenizer tests or unrelated query improvements as acceptance. Preserve original installation/index and source audio; no authentication changes or original app execution. Work, dependencies and diagnostics stay on E.

| Step | Status | Required evidence |
|---|---|---|
| Trace actual original search contract | completed | Schema-weighted BM25 plus native fusion reproduces armor's first eight file positions and displayed scores; first thirteen IDs match with one near-tie pair reversed. CPU/GPU is ruled out. Chinese preprocessing remains a separate open validation track. |
| Implement evidenced parity repair | completed | TDD for lexical/scoring, persistent eleven-field FTS and mixed-script query routing. Exact raw BM25 parity and FPS first-three recovery verified; pure-spider translation remains a separate diagnostic. |
| Repair native translation beam stopping | completed | Native beam state machine, whole-vector special-ID filter and translation-only suffix cleanup implemented. 89 beam/translation/routing tests pass. The recovered cleaned English produces original spider top10 order/display scores. |
| Validate and deliver usable package | completed | Reviewed 1810 worker passes real-library armor/English/FPS/spider controls, including screenshot-exact spider top10 and FPS top13 scores/order; exits cleanly. Launcher selects 1810, existing user profile/cache retained, original 1530 binary hashes unchanged. No native-GUI playback acceptance claimed. |

Explicit follow-up boundary: native candidate-admission counts, auxiliary enrichment and complete near-tie/tail order are not fully reproduced. The all/auto/manual policy contract is preserved; all mode intentionally remains untruncated. These are deferred, not represented as completed parity work.

Parent owns actual route/input/matrix verification. A bounded independent static sidecar audits only score-combination functions and their constants. Neither audit executes or modifies the original application.

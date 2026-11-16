# Active search contract investigation

Status: the ranking, Chinese beam-stop, target-token filtering, translated-suffix and mixed-script root causes are reproduced and repaired. Full-library source checks and the final reviewed 1810 packaged worker pass the screenshot controls. The launcher now selects that package with the existing user profile. This is not a claim that every candidate count or tail position is identical.

## Proven repair

The old app combined rank positions with equal RRF and indexed five merged fields. The actual single-library path combines CLAP values with eleven-field, schema-position-weighted BM25 and additional gates. Its twelve positional weights are `(5,3,2.5,2.5,2.5,2,0,0,2,1,1,1)`, including the leading unindexed `file_id` column. Semantic lexical expansion is OR-based, not the old AND query. SQL limits each library's text candidates to 2000 before global inverted min/max normalization.

`native_rank.py` implements the recovered pure lexical/normalization/fusion contract. `semantic_text_index.py` builds an owned per-library persistent FTS cache from preserved metadata, validates schema7 revisions, updates changed rows, and does not reopen original indexes. Independent comparisons against the original read-only snapshot produce exactly equal IDs and raw BM25 values for all 1613 armor hits and 2000 English spider/fire hits: maximum score difference **0.0**. Reopening requires **zero** metadata projections. Cancellation and invalid binding/revision tests cover fail-closed behavior.

The native query preparer separates mixed Chinese/non-Chinese runs. Previously Marian received the entire FPS sentence. It now receives only `游戏中主角修甲时铁板与衣服接触摩擦声`, preserving `FPS` and the original `修甲` spelling. After the beam/suffix repair, this literal reproduces all thirteen file positions and displayed scores in the user's screenshot: .64, .62, .61, .60, .60, .59, .56, .53, .50, .48, .47, .46, .45.

For `蛛丝发射`, the old beam search stops at step 6 merely because four finished candidates exist. At that point the best continuing candidate can still beat the worst retained finish. The native score-based stopping rule continues one more step and generates `The spiders are firing.` instead of `The spiders fire.`. A single-variable ablation that adds the old stop condition to the recovered loop restores the old output exactly. This establishes causality rather than fitting an English replacement to the desired search results.

The native target decoder removes all start/PAD/EOS IDs, then the query cleaner removes the translated sentence's trailing period. The final CLAP text is therefore `The spiders are firing`, with its capital T and no period. English literals are not changed. The fully integrated app now reproduces the spider screenshot's first ten file positions and displayed scores (.55, .40, .38, .37, .37, .37, .37, .36, .36, .35). Mixed input is cleaned at each generated-run boundary, not by stripping punctuation from copied English runs.

Full-corpus source-service verification: `armor` matches 49/50 reference members and 34/50 positions; `The spiders fire.` matches 50/50 members and 40/50 positions. Leading armor positions and displayed scores agree as described in the diagnostic receipt. Cold first search including FTS construction took 24.7 seconds; subsequent sampled source-service searches took 3.0–5.4 seconds. These are measured query timings, not playback/render FPS claims. The later mixed-FPS cold/model run took 40.9 seconds under concurrent testing/build load; no faster first-load claim is made.

Final-source artifacts: `.cache/native-search-repair-final-20260909-1803/report.json`. Spider has 47/50 reference members and 31/50 positions, while the displayed first ten match exactly. Armor has 49/50 members; English spider/fire has 50/50. FPS's full top50 reference is not present in that report; its thirteen screenshot rows are instead explicitly asserted in the packaged verifier. No query-specific override or changed model weight is used.

Current explicit all/auto/manual retrieval controls are preserved; all mode still includes 141638 eligible candidates rather than native admission/candidate-cap behavior. The UI identifies recovered ranking separately from optional CLAP threshold filtering. Native K0, min-result helper semantics, auxiliary enrichment and exact near-tie ordering remain outside this verified repair. Do not describe the remaining total-count and tail-position differences as completely solved.

The owned user's new persistent lexical cache was prebuilt in 7.86 seconds (157738 metadata projections, 1613 armor lexical hits); main catalog size/mtime remained unchanged. Further searches reuse it without reimporting or rereading original indexes. Cache size is about 98 MiB, on E. Earlier cold timing figures above include concurrent diagnostic load; they are not steady-state playback/render benchmarks.

Beam/translation evidence: `.cache/native-translation-audit-20260909/{BEAM_HANDOFF,POSTDECODE_HANDOFF}.md`, `beam-proven-diagnostic.json`, `postdecode-final.json`. Focused validation includes 180 combined scoring/cache/beam/translation/service/cancellation tests, 37 post-review translation/routing tests, 59 UI tests, and the earlier 271 search-integration tests. Builds pass with existing nonfatal linker/PyInstaller hidden-import warnings; packaged query execution, not build success alone, is the acceptance gate.

## Runtime hypothesis rejected

The running original process loads ONNX Runtime 1.24.2 from its existing AppData GPU runtime, rather than the installation-directory 1.24.4 CPU DLL. Existing DLLs were copied to the E-drive diagnostic directory with SHA-256 verification; no runtime was installed or upgraded.

An isolated, statically linked C++ host calls the public ONNX Runtime C API. It does not load or call SoundSeeker application code. Its profile records 4,326 CUDA and 539 CPU node executions. For seven exact query inputs, CPU/CUDA embedding cosines are at least 0.999992 and the wrong leading results persist. Upcasting the supplied half-precision weights to float32 also preserves those wrong leaders. Neither provider switching nor a precision switch is a justified relevance repair.

Artifacts: `.cache/active-gpu-runtime-20260909/{native-cuda,cpu,cpu-float32}.json`, their embedding outputs, `scripts/diagnose_cuda_host.cpp`, and `scripts/diagnose_active_gpu_runtime.py`. Python-host CUDA initialization fails with Windows error 1114; that failed attempt is not GPU acceptance. Only the successful C++ host/profile establishes CUDA execution.

## Actual route correction

The actual caller at `0x142E33130` has a separate single-library path. With one indexed library and no extra-library pointers it bypasses the previously audited multi-library function at `0x142E38470`. Forced text uses `0x142F97F40`, not the multi-library text function. The non-forced path tests predicate `0x142F949C0` and, on the non-text branch, reaches `0x142F8F370` after preparation at `0x142E467D0`.

The single-library semantic loader contains its own lexical map producer and calls the shared weighted fusion at `0x142F86280`. Optional candidate replacement and auxiliary enrichment must be distinguished from the direct semantic dot product. Their applicability and exact input preparation remain under audit.

The proven direct semantic kernel is float32 inner product, not `(cosine+1)/2`, `1-cosine`, or a sigmoid. The recovered fusion is score-based, with semantic/text gates, rather than the personal app's equal reciprocal-rank fusion. This proves a policy difference, not by itself its exact effect on the supplied queries.

Artifacts: `.cache/active-gpu-runtime-20260909/main-caller.asm`; `.cache/native-score-audit-20260909/{FINDINGS,EXTENSION-FINDINGS}.md`. Read the extension's applicability correction before using the earlier report.

## Other bounded observations

- Original UI AI requests use `precise`; cached adapter inspection shows its UI `top_k`/`auto_threshold` fields are not forwarded as those explicit arguments. Do not equate the original mode with the personal `hybrid` implementation by label alone.
- Single-library output helper `0x142F878E0` inspects fused score at candidate offset `+0x18`, threshold constant `0.2`, a supplied minimum count, and a separate maximum getter whose compiled fallback is 2000. This is not the personal median/MAD cosine policy. Runtime count arguments and caller reachability must be retained when reproducing it.
- Post-search personalization `0x142E36220` uses an additive adjustment with coefficient `0.05`, not the personal multiplicative usage prior. The available original user-data snapshot has zero favorites, user interactions and library favorites; an enabled UI switch does not demonstrate an effective bias for the saved queries.
- Original saved English evidence is `The spiders fire.` with its period. The user's later personal-app screenshot lacks the period; these produce different vectors in the supplied model. Neither blanket lowercasing nor punctuation changes reproduce the reference controls, so none is shipped.
- The original loopback API returns 401 without a developer key. The user confirms no key is available. No authentication database, token discovery or bypass is used.

Original installation, index and audio remain unchanged. Diagnostic artifacts stay on E. `Start-SFX-Desk.cmd` now selects `portable-candidates/native-search-20260909-1810/SFX Desk Personal`. The 1530 rollback app and worker retain SHA256 `03049bd6db726b6490cd581aa6a5957f4b0e0769d2a4ce8adb7d52524a9c1161` and `98de608e1d31ccfc42b76a773e573e831b46395d38a8ef46f90ce20bda8a41c0` respectively. Final package receipt: `.cache/native-search-repair-final-20260909-1803/packaged-report.json` (all four real-library controls, clean worker exit). GUI playback/rendering was not newly accepted in this accuracy-focused turn.

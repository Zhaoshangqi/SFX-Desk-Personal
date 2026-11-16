# Search-query fidelity audit — installed 1.1.5 requests vs current personal source

Date: 2026-09-09, source/hash observation through 05:39:47 +08:00. **Static, read-only comparison; no runtime, quality, performance, or GUI acceptance.**

## 1. Decision summary and scope

| Order | Priority | Concrete next implementation | Evidence boundary |
|---|---|---|---|
| 1 | P1 — QF-01 | Give keyword refinement an explicit, versioned query parser/matcher instead of treating its input as ordinary FTS5 search. | Original client-side refinement grammar and current FTS construction are both visible. This does not establish original root keyword-search grammar. |
| 2 | P1 — QF-02 | Preserve ancestor text context as a separate effective semantic query for refinement, while retaining the complete parent-membership constraint. | Original bridge concatenates ancestor and child queries; current worker embeds only the child. Original native transformation into CLAP input remains unknown. |
| 3 | P2 — QF-03 | Make keyword refinement a stable subset of its parent ranking, not a fresh BM25/RRF ranking. | Original array filtering preserves order; current worker reconstructs keyword rank. Pair with QF-01. |
| 4 | P2 — QF-04 | Add separately represented keyword-include/exclude constraints, without inserting those operators into CLAP text. | Original UI and native request fields are proven; original backend matching details are not. |

**Do not prioritize another RRF implementation, another relevance-gate UI, or an assumed original auto-threshold formula.** Those first two capabilities already exist. The original personal text bridge omits the frontend's `top_k` and `auto_threshold`, so native defaults cannot be derived from them.

Authority/scope: the master plan authorizes subagent-driven work at `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-08-full-fidelity.md:3`; its current R2 row at line 35 remains `in_progress`. The accepted `browse-read-20260909-0445` candidate is also named at `E:\zhaoshangqi\AI\soundseeker-model-kit\README.md:7`. This sidecar does not change the candidate, full57/R2 scope, source, packages, or acceptance status. Parent-owned search-performance/quality fixture infrastructure is not duplicated here.

Only this Markdown report is written, using `apply_patch`. No original process or index access, resource execution/import, test/benchmark/build runs, installation, GUI/browser/DAW/clipboard/control, package changes, or memory writes. Neither `D:\soundseeker` nor `D:\seekersuoyin` was opened by this audit. Examples below are deductions from source, not executed searches. Suggested checks are contract assertions for the parent's existing infrastructure, not new fixtures or test results.

## 2. Evidence identity and anchors

### 2.1 Extracted reference verification

Manifest: `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\manifest.json:1`, SHA256 `3ad02a91b90b43d10d157ec85ca0b767991d80f4962d110de5aa9371f840ede5`.

Read-only `Get-FileHash -Algorithm SHA256` and file-length comparison matched **26/26 resources with hash entries**. The other three manifest entries, `/js/drag.js`, `/js/virtual-table.js`, `/js/search-core.js`, explicitly say `No validated embedded Brotli stream found`; they are not validated resources or unexpected hash mismatches. No conclusions rely on them. Both extracted `state*.js` files were inspected.

The manifest records source `D:\soundseeker\SoundSeeker.exe`, 80,462,848 bytes, SHA256 `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`, and `sourceUnchanged:true`. These are **recorded extraction provenance**, not a fresh check of the installed EXE/version. “1.1.5” identifies the supplied reference baseline; this audit verifies the extracted resources against that manifest.

| ID | Verified absolute path | Bytes | SHA256 |
|---|---|---:|---|
| O1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\search.js:1` | 89367 | `d89aad64faf6903a1ce84dcd8f7a3914a14ee4495be1522296556c7796dba862` |
| O2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\endpoint-routes.js:1` | 18988 | `cce231228dada55230dce55a594a541303e63bcb58ec3bca3af62dd883e6b6f5` |
| O3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state-core.js:1` | 20188 | `267dba1ba69f5c676c0ceda6851dc9aadea3dcccc4ef426f1144f795a606a897` |
| O4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state.js:1` | 7233 | `dc025375aebd0868c85f140270fe6de7094e185a263e350952e70cc3393ba821` |
| O5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html:152` | 169427 | `fcbd00bf65d1d9d77e5fa589f5cf580a9e5e100c947f18847e8f13c98c7835c3` |

Minified anchors below use **zero-based UTF-16 code-unit offsets (`u16`) in UTF-8-decoded text**, obtained with .NET `ReadAllText`, `IndexOf`/regex, and bounded `Substring` windows. These are not byte offsets, one-based columns, or the Unicode-character numbering in older audits. O1–O4 are single-line resources. They were read as data, never evaluated. Reimplement behavior independently; do not copy/distribute reference assets.

### 2.2 Current source identity

All **13 files in this table** matched their entries in `E:\zhaoshangqi\AI\soundseeker-model-kit\reports\browse-read-source-manifest-2026-09-09.json:1` during this audit. That manifest's SHA256 is `dbccaf4a6c06685a5c221d9ae362f103395049735438a7bfafe0d2f751422f7e`; its recorded capture time is `2026-09-09T05:22:08.0649896+08:00`. This establishes relevant source identity, not a new executable/package validation or a freeze of the parent's entire working directory.

| ID | Absolute source anchor | SHA256 |
|---|---|---|
| S1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:34` — `fts_query`; search starts line 172 | `fcfdb2de8567380e8ef4434a4e0c7288e17c36437cf0057bcf3b0ccdb8f45b8a` |
| S2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\organization.py:51` — `search_options` | `7a263c82a0d461e13936419122545045f0d5897a6f5d2dc1336bd9220636bafa` |
| S3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\retrieval_policy.py:37` — `apply_retrieval_policy` | `e2bfe4dbc2b44aee5e19d3d6aaeb40357100a8d996dc78b128b5460537c054e4` |
| S4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\runtime.py:102` — tokenizer; `embed_text` line 114 | `86eb6142c4efcf0aad813db6a970c4e04ccb06fd1e4af39231a24d8d42fa2432` |
| S5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\translation.py:15` — Chinese detection; translation line 84 | `22d7ed8238652f597a5e7a6a5f358ab96805e78cda8889c4ef220c718c132aea` |
| S6 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:374` — `runSearch`; mode UI line 1050 | `46edfdff465c3eab112b15d3c1b27b9eff6794795b0102e9c72c7f62787c2c58` |
| S7 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\search-model.ts:20` — policy conversion; parent request line 119 | `443bdf707892fe68d2fb820a39b74ccdde701e97323544067e9fdb9150a0ca93` |
| S8 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\app-result-columns.ts:39` — initial column state | `32d4000a659f41fb2701aea2336190684aec9a3874b019a5fda97531ddf00537` |
| S9 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\RetrievalPolicyControls.tsx:10` — explicit policy selection | `769d362a85a6f4202653c529163ebdc39f4a4ce92429fd0c97bf8501ee85a07c` |
| S10 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\RetrievalStatus.tsx:3` — explanations; algorithm disclaimer line 29 | `f78478f0de87580b8d21935106ba0094474ab96c9cebcc39be3774776d59ec88` |
| S11 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:47` — `put_details`/FTS projection | `581332c56628921dd8bae7729e914b283eb578f3e55d932cbc6ae13e92e2fbeb` |
| S12 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_schema.sql:18` — `detail_fts` | `355d2e52e746c0f18e2ca9169e94f4bc3a999c97383ca6c4497e74be0ca457d5` |
| S13 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_personalization.py:1` — existing personalization policy module | `82159d8533578955eab51585e8a1f6f5944cbb723c527ab9b268b0c6a434ec18` |

## 3. Proven request contracts, not inferred native algorithms

O4 imports state/API from O3 (`u16=207`, `state-core.js`). O3 `api` (`u16=7194`) dispatches through `routeEndpoint` when `__SOUNDSEEKER_IS_SIDECAR__` is true; it returns the personal handler's result/error, not an HTTP fallback. Its non-sidecar branch serializes the body to HTTP. Consequently, the following layers must not be collapsed:

| Operation / exact original anchor | Frontend construction | Personal native invocation actually visible | Current personal implementation |
|---|---|---|---|
| Root text/AI — O1 `doSearch`, `u16=12770`; body near `13523`; O2 `_h.search`, `u16=657` | `query=S.searchQuery`, `top_k=2000`, `mode=text` for keyword UI or `precise` for AI UI, `auto_threshold=true`, personalization default `neutral`, optional filter array. | `search_inprocess({query,mode,filters,personalizationMode})`. **No `top_k` or `auto_threshold`.** | S6 lines 381, 416 sends trimmed query, `hybrid/keyword/semantic`, optional explicit retrieval policy, and `limit=200` for page hydration. S1 lines 245, 288 ranks all allowed semantic candidates; this is not a 200-candidate cutoff. |
| Semantic refinement — O1 `_drillIntoCurrentNode`, `u16=20272`; ancestor/body near `20906`; O2 `_h.refine`, `u16=1166` | `parent_query` is all ancestor-node query strings joined with spaces; child `query`, parent `file_ids`, `top_k=2000`, `auto_threshold=true`, personalization and optional filters. No explicit `mode` in this body. | `search_inprocess({query: parent_query + " " + query, mode: a.mode, filters})`. **Does not forward `file_ids`, `top_k`, `auto_threshold`, or personalization.** Here `a.mode` is absent in the shown caller; native default unknown. | S6 lines 384, 412 adds parent snapshot/node identifiers; S1 lines 247, 285 constrains IDs but embeds child text only. Existing full-parent scope is stronger than this visible original bridge and must stay. |
| Keyword refinement — O1 `submitRefineSearch`, `u16=73579`; `_drillKeyword`, `25820` | Separate refinement mode selects local filtering of `t.results`. | **No native search/model invocation in this branch.** | S6 lines 416, 1050, 1062 uses selected search mode plus “within all current results”; keyword mode enters S1's ordinary FTS ranking path. |
| External audio — O1 direct invocation `u16=77817`, selected-path invocation `81638`; O2 `_h.searchAudio`, `5858` | Actual file dialog path requests `search_audio` with bytes/name, `maxResults=30`, `minScore=null`; selected-path route also sends 30/null. | Generic endpoint handler instead maps `max_results || 20` and nullable `min_score`. **30 is the shown UI request; 20 is a different handler fallback. Null does not prove zero threshold.** | S1 lines 267, 287 consumes a prepared external embedding, scores the complete allowed set, then applies the explicitly chosen policy. Current UI defaults to all candidates, not a 30-result surface. |
| Internal similar — O2 `_h.searchSimilar`, `u16=5273` | Handler accepts file ID, optional top-k and self-exclusion. | `search_similar({fileId,topK:a.top_k || 20,excludeSelf:a.exclude_self !== false})`. No explicit score threshold in this handler. | S1 lines 249, 269 excludes the reference ID; uses indexed embedding or re-embeds the source, then ranks the allowed set. Native original defaults/formula are unknown. |

Mode state is also not a direct naming equivalence: O3 `searchMode` at `u16=3542` initially defaults to `text`; O1 `_syncSearchModeSeg` at `u16=1583` subsequently restores eligible AI preference or forces keyword for unavailable SKU. S8 initializes `hybrid`/neutral/all; S6 offers three text modes. Do not rename current pure semantic mode to original `precise`, or assume initial `text` is the final ready-mode default. Paid-feature/SKU gating is not CLAP relevance gating and is not an implementation target for the independent app.

## 4. Implementable differences

### QF-01 — P1: keyword refinement uses a different language and field boundary

**Original proof:** O1 `_KEYWORD_FIELDS` `u16=22848`; `_lexKeywordQuery` `23113`; `_keywordTokenToAtom` `23815`; `_parseKeywordQuery` `24265`; `_keywordHayTokens` `25060`; `_filterResultsByKeyword` `25448`. The parser normalizes curly quotes, accepts case-insensitive OR/comma alternatives, shallow parenthesized alternatives, leading-minus exclusions, phrases, and explicit trailing `*`. It ignores standalone audio-extension atoms. Required groups are ANDed; alternatives within each group are ORed; exclusions reject a matching alternative. It is **not a general recursive Boolean/FTS5 parser**. Nonblank input with no required atoms yields no results.

The matcher lowercases a joined projection of filename and explicit `sm_*`/UCS fields. It splits camel-case/acronym boundaries for word-token checks. Plain ASCII terms require tokens; explicit prefix terms use token starts; phrase, CJK, and non-ASCII/non-alphanumeric terms use substring behavior. It does not include arbitrary filesystem paths in `_KEYWORD_FIELDS`.

**Current proof:** S1 lines 34–39 passes through input containing ASCII quotes, uppercase `AND/OR/NOT`, or `word:`. Otherwise it ANDs quoted prefix expressions for only the first 32 whitespace-separated items. Both root and within-parent keyword requests use this helper at lines 252–263. S12 line 18 declares `unicode61 remove_diacritics 2`; S11 lines 59–63 indexes filename, description, keywords, combined category/collection/vendor, **and path**. This is not the original refinement field/token contract. Raw FTS execution is outside the semantic exception handler, so invalid FTS expressions can fail the search before reaching CLAP.

| Input | Original client refinement meaning | Current `fts_query` construction, statically derived |
|---|---|---|
| `metal or wood` | Either word, case-insensitive OR syntax | `"metal"* AND "or"* AND "wood"*` |
| `metal,wood` | Either word | `"metal,wood"*`; no conversion to an OR group |
| `metal -wood` | Require metal, exclude wood | `"metal"* AND "-wood"*`; no exclusion operation |
| `metal` | Whole ASCII token; prefix requires `metal*` | `"metal"*`, implicitly a prefix |
| `metal wav` | `wav` atom ignored; require metal | `"metal"* AND "wav"*` |

Curly-quoted phrases, unsupported/multiple wildcards, path-only matches, and input beyond 32 words are additional source-provable contract differences. No result counts or SQLite error text are asserted from these unexecuted examples. Original **root** keyword tokenization, Chinese segmentation, and operator handling remain native-backend unknowns.

**Implementation boundary:** introduce a named/versioned keyword-refinement policy with independent parser and canonical metadata projection. Do not silently reinterpret existing saved root FTS queries. Apply it across the complete parent snapshot, not the visible page; retain cancellation/identity checks and bounded reads. Do not execute or embed the original JavaScript. Decide explicitly whether unavailable legacy metadata fields can be mapped faithfully; current generic FTS must not be advertised as exact field parity.

**Acceptance shape for parent:** assert the input-to-predicate cases above, curly quotes, negative groups, extension-only/no-positive input, exact vs prefix, camel-case/CJK and path-only discrimination, plus a match outside the first page. Document length rejection rather than silently dropping words. No CLAP call for keyword-only refinement.

### QF-02 — P1: parent scope survives, but semantic ancestor context is dropped

**Original proof:** O1 assembles `_pathToNode(t.id).map(e=>e.query).join(" ")`; O2 `u16=1166` concatenates that text and the child before invoking `search_inprocess`.

**Current proof:** S7 `nodeParentRequest` lines 119–122 sends a scope identifier only. S6 lines 416–421 sends `configuration.query` unchanged alongside it. S1 loads/validates the parent and intersects IDs at lines 200, 227, 247, but lines 216–218 translate only the child; line 285 calls `embed_text(translated_query or query)`. The parent's query strings are not composed into the text input.

For a text chain `metal door` → `heavy`, the proven original native **request text** is `metal door heavy`; current model-facing text is `heavy` (or its translation for a Chinese child). This proves input-context divergence, **not** that original CLAP embeds that string verbatim or that one ranking is better.

**Implementation boundary:** retain leaf/display query separately from a versioned effective context query, deriving trusted ancestry from stored execution state. For ordinary text ancestry, compose the ancestor text and child before current translation/embedding; include policy/context in search identity and persistence so reopening cannot silently change results. Define how audio-label and keyword-expression ancestors participate rather than blindly feeding filenames/operators to CLAP. Keep original complete-parent membership, fail-closed expiry and identity protection; **do not reproduce the original bridge's omission of `file_ids`**. Pure keyword refinement should remain a predicate, not inherit semantic prompt composition.

**Acceptance shape for parent:** verify the effective input for a three-level text chain and Chinese child; prove scope does not expand; prove context survives restore and changes cache identity. Check long ancestry against the existing 77-token CLAP limit so a new policy cannot silently discard the child qualifier. Original tokenizer/context-window handling is still unknown.

### QF-03 — P2: keyword refinement rebuilds rank instead of preserving parent order

**Original proof:** O1 `_filterResultsByKeyword` returns `e.filter(...)`; `_drillKeyword` at `u16=25820` installs that array directly as child results. It neither calculates new keyword scores nor invokes CLAP. This preserves the parent node's result-array order and existing result objects, irrespective of any later display-sort operation.

**Current proof:** parent membership becomes an unordered `allowed` set in S1 lines 245–248; keyword candidates are sorted by BM25 at line 263; lines 303–310 calculate new rank scores, including single-list `1/(60+rank+1)`. Keyword refinement in relevance sort therefore does not preserve the parent semantic order or score provenance. S6 exposes “within current all results,” not a separately specified stable-filter operation.

**Implementation boundary:** for keyword-refinement semantics, filter the ordered parent snapshot and preserve its score domains/provenance. Keep explicit name/duration/random display sorting separate. Do not globally change root keyword ranking or replace the complete snapshot with currently hydrated rows. Implement alongside QF-01; neither requires another model or a new performance harness.

**Acceptance shape for parent:** a parent order `[91,14,8]` with matches `{91,8}` must retain `[91,8]` even when independent BM25 would prefer 8; scores remain attributable to the parent. Include a non-first-page match and unchanged parent membership identity.

### QF-04 — P2: separate include/exclude keyword constraints are absent

**Original proof:** O1 filter definitions at `u16=54226` expose `keyword_include` and `keyword_exclude`; `_buildApiFilters` at `55764` maps `type`, `op`, value(s), and bounds into separate filter objects. O2 `_INPROC_FILTER_TYPES` at `u16=6` accepts both; `_h.search` forwards `filters` alongside, rather than inside, `query`.

**Current proof:** S2 `validate_filters` lines 25–31 allows library/UCS/extension/tag/playlist/path/favorite and numeric constraints, not keyword include/exclude. S6 lines 416–420 and 1055–1062 have no corresponding independent query constraint. Putting `-wood` in current hybrid query is not an equivalent workaround: S1 gives that same query to FTS and, after possible translation, CLAP; QF-01 shows it is not currently parsed as exclusion either.

**Implementation boundary:** add explicit include/exclude state and validated execution/persistence fields, leaving descriptive CLAP text separate. Apply independently specified lexical constraints to the allowed candidate set before semantic ranking/gating, including within-parent intersection. Reuse the versioned lexical policy where appropriate. This is a proven **missing request/UI capability**; exact original native fields, match semantics, and filter/gate ordering cannot be recovered from the forwarding code alone and must not be claimed as replicated.

**Acceptance shape for parent:** toggling an exclusion changes eligibility but not the effective descriptive CLAP string; included/excluded rules survive restore, constrain all semantic candidates, and never widen parent scope.

## 5. CLAP inputs and gate: current facts, remaining unknowns

| Topic | Current static evidence | What this original resource audit does / does not prove |
|---|---|---|
| Text preprocessing | S2 lines 13–16, 54 trims/validates query, max 1024 characters. S1 lines 216–218 translates CJK-containing queries only for non-keyword, non-reference search. Hybrid additionally queries FTS with both original and translated strings at lines 257–263. S5 detects U+3400–U+9FFF and validates translation output; S1 line 285 sends translated or original text to CLAP without adding a service-level prompt template. | Root bridge forwards query text without a visible translator; refinement explicitly concatenates context. Native translation, token rewriting, boilerplate/prompt prefixing, negative-term handling, and precise-mode internals are **unknown**. The original frontend keyword parser cannot establish those native algorithms. |
| CLAP token/input contract | S4 line 16 sets 77 tokens; lines 104–109 enable tokenizer truncation/padding; lines 132–138 encode the supplied text and send IDs/mask to the text session. Audio references select supplied embedding, active indexed vector, or current audio embedding at S1 lines 267–285. | Same model identity alone would not prove equal input preprocessing. Original native tokenizer config, audio decoding/downmix/windowing and vector aggregation are not established by these request resources. Do not add guessed text prefixes or change translation/model/audio preprocessing on that basis. |
| Current default and score domain | S8 line 39 initializes `all`. S7 lines 7–17 and S3 lines 7–28 normalize `all` to absent policy; S3 lines 56–57 then leaves ranking unchanged. S1 lines 303–310 already implements equal-rank fusion with constant 60. Gate is applied afterward, before optional personalization at lines 312–316. | O1's root/refine `auto_threshold=true` is a frontend request fact only. O2 does not forward it to personal text/refine native calls. Neither original native default-on gating nor a numeric threshold is proven. A fresh automatic-default switch would be an independently chosen product policy, not a verified fidelity fix. |
| Explicit auto/manual behavior | S3 lines 71–100 gates raw CLAP similarity, not RRF score. Auto uses median + `3 * 1.4826 * MAD`, clamped to [0.20,1], for at least 32 semantic candidates; otherwise 0.20. Manual uses a validated [-1,1] threshold. Hybrid unions accepted semantic IDs with **all keyword IDs**, including below-threshold/non-vector matches. Keyword mode and browse bypass gating. Zero accepted results are not padded. | No original native formula, distribution population, order of fusion/gate, or keyword exemption rule is established. Current `clap-tail-v1` is correctly labeled independent by S10 line 29. Keep its calibration with the parent's existing quality work, not this sidecar. |
| Failure and readiness | S1 lines 280–298 records translation/model failure or missing semantic candidates; hybrid can publish keyword-only results. With an explicit policy, S3 lines 64–69 reports unavailable/no-semantic reasons; all mode returns earlier with `all_candidates`, leaving the separate warning as the signal. S6 line 1076 renders warnings. | O1 `doSearch` at `u16=12770` queues AI queries while `serverReady` is false; O5 lines 1373–1381 retries only the still-current AI query when ready. O1 `submitRefineSearch` at `73579` also guards semantic refinement readiness. This is a proven UX difference, not evidence of an equivalent current ready-state API. Coordinate explicit waiting/retry vs degraded-mode treatment with the parent's lifecycle/concurrency work; do not bolt on blind retries or reject all keyword browsing. |
| Result surface | S1 ranks full allowed candidates and snapshots the resulting membership before paging; S6 requests 200-row pages. | Original root `2000` is dropped by the personal bridge; external audio UI explicitly requests 30. These facts do not authorize shrinking current full snapshots or claiming original full-catalog search depth. If a focused surface is wanted, distinguish displayed subset and full executed membership. |

## 6. Handoff and limits

Implement QF-01/QF-02 first; pair QF-03 with keyword refinement, then QF-04. Version changed query semantics and preserve existing saved-query behavior, complete-parent scope, durable identities and column ownership. The source anchors and small assertion shapes here can feed the parent's existing infrastructure; no alternate benchmark or quality-fixture project is proposed.

This report does **not** reinstate stale historical claims that personalization, relevance controls, full snapshots, external reference input, or search-tree persistence are absent. Current source already contains these mechanisms. It does not prove runtime frontend presentation, CLAP quality parity, native thresholds/RRF variants, throughput, original installation state, or any remaining full57 acceptance gate. No tests or benchmarks were run, and neither R2 nor the full goal is marked complete.

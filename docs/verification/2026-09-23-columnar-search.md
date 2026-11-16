# v24 exact-search and first-page optimization

## Implemented

- Large hybrid focused/auto/manual searches keep fused IDs/scores in numeric arrays until the existing exact retrieval policy selects retained rows. Full semantic scoring, duplicate resolution, score bits, global distribution, lexical-only cap and stable tie order are unchanged. Small inputs and public generic callers retain their original paths.
- Startup workspace and validated first-page cache reads overlap. Display still waits for matching workspace, request lifetime and search sequence; cache miss uses full browse.
- Default startup no longer launches the unused ANN builder. Explicit legacy progressive/fast requests lazily start it. Default full retrieval stays exact. The one-second warmup delay is removed; preparation still runs asynchronously with foreground priority.
- Production data/index/audio files were not modified. A read-only check found the existing startup cache valid; its binding check took 7.53 ms in that observation, not a native launch-time benchmark.

## Measurements

Paired real-catalog benchmark: `.cache/columnar-search-pairs-3c93986a/report.json`. Same isolated service, models/query caches ready, alternating old tuple/new columnar paths, 20 queries, about 222k searchable vectors. All complete retained snapshot SHA256 hashes match (IDs, order, score fields). This pair isolates columnar processing; both paths use lazy ANN preparation.

| Backend milliseconds | Old tuple path | Columnar path |
| --- | ---: | ---: |
| Mean total | 371.39 | 312.68 |
| Median total | 352.96 | 328.02 |
| Mean fusion/filter stage | 101.75 | 69.11 |
| Total range | 290–656 | 255–371 |

Fresh query-cache benchmark: `.cache/exact-search-6d84e5ee/report.json`. Model/index preparation was completed before measuring queries (8.75 seconds); OS cache not flushed. Fresh queries: 461–1040 ms, median 690 ms. Repeats: 297–627 ms, median 339 ms. These are not native click-to-render or cold model timings.

Unprepared first-query probe: `.cache/first-exact-search-e7f17610/report.json`. Fresh process, unloaded inference sessions, empty query caches, existing catalog/index/OS caches. First `森林里的鸟叫`: 13093 ms (translation 6600, encoding 3556, snapshot 1648); repeat 301 ms with identical complete snapshot. This deliberately bypasses app warmup and demonstrates why a universal immediate first-search claim is not justified. Constructor took 57 ms, elapsed before first query 331 ms. ANN remained idle.

Experimental serialized ONNX graphs: `.cache/session-probe-337b63b5/report.json`. Small CPU sample produced identical intermediate output hashes, translations and embeddings, but combined session initialization was slower: source with serialization about 6111 ms versus optimized reload about 9617 ms. This experiment is NOT enabled in production and is not claimed as a speed improvement or general parity certification.

A subsequent ORT-format experiment (`.cache/session-probe-5fe26912/report.json`) loaded the three saved graphs in 328/653/847 ms, about 1828 ms combined. Three translations and five text embeddings, including captured inference outputs, matched byte-for-byte. The source phase also wrote optimized artifacts, so its roughly 21-second timing is not an equivalent ordinary-load baseline. This limited result does not certify all queries, hardware portability or full cold-search latency; these graphs are NOT used by v24. The user explicitly rejected a persistent-background mode: closing the application must fully exit and release model memory. No resident process, startup service, or scheduled preloader is authorized or implemented; future cold-start improvements must respect this boundary.

No benchmark here measures native window creation or first rendered material frame. Universal one-second launch/search is not established.

## Validation

- Original failing regressions reproduced for columnar interface, concurrent startup read, unused ANN startup and artificial delay.
- UI startup/history/workspace/status/preview regression: 148 passed (`.cache/v24-ui-regression.log`).
- Initial numeric/policy regression: 253 passed, 3 opt-in timing tests skipped (`.cache/v24-column-green.log`).
- Initial service/ANN/integration regression: 103 passed (`.cache/v24-integration.log`).
- A separate 20-second faulthandler diagnostic run did not complete; it is not counted as passing. Final unrestricted regression is the release gate.
- Final unrestricted regression: 355 passed, 3 opt-in timing tests skipped (`.cache/v24-final-backend-tests.log`, 258.45 seconds). A read-only stack sample during the long run located fixture SQLite/history initialization; no user process was stopped and the run finished normally.
- TypeScript/Vite and release desktop builds passed. Desktop linker emitted its library-creation warning, not a failed build.
- Worker build and source-parity gate passed: 27 modules match (`.cache/v24-package-parity.log`).
- Packaged lazy-ANN and full/progressive parity gate passed: `.cache/progressive-package-qa-f26c6d4ce3/report.json`; focused search leaves ANN idle, explicit legacy preview starts it, complete results unchanged, exit 0.
- Packaged GPU indexing and Chinese search gate passed: `.cache/gpu-worker-qa-259bee2175/report.json`; two valid files completed, one corrupt file skipped, exact translation math enabled, exit 0.
- Candidate: `portable-candidates/columnar-exact-20260923-v24/SFX Desk Personal`. Both official launchers target it; old launchers are backed up under `.cache/v24-release` and the v23 candidate remains intact. No user app restart was performed.
- Manifest `.cache/v24-release/manifest.json` inventories 381 files. Data-location sidecar remains unchanged. Experimental optimized graphs are not in the package.

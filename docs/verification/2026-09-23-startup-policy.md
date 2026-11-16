# Earlier first page and exact search overhead

## Changes and boundaries

- The UI previously requested the validated startup catalog only after the library listing finished. It now requests it after workspace readiness, independently of the listing. Native cache integrity and workspace validation remain unchanged. This does not fabricate a search snapshot or history item. Missing/invalid caches still fall back to a full browse.
- Search now skips repeated Python scalar-type inspection only for internal numeric vector results. Public input validation, finite/range validation, full scoring, median/MAD threshold, result retention and ranking remain unchanged.
- No production database/index writes, rescans or running-app restart were performed for this change.

## Tests

- Regression reproduced before implementation: startup test failed because cached rows were absent while library listing was unresolved; 21 existing tests passed.
- Startup/history/workspace/preview/status regression: 146 tests passed in `.cache/startup-early-regression.log`.
- Additional final startup regression (including new search before listing returns): 23 passed in `.cache/v23-startup-final.log`.
- Backend policy, integration and scope cache: 195 tests passed in `.cache/v23-backend-tests.log`.
- Frontend TypeScript/Vite build and release desktop build passed. Desktop linker emitted a warning; see build log.

## Isolated catalog measurement

`.cache/catalog-policy-pairs-77096070/report.json` alternates old/new implementations in the same service over 20 queries, with models and query caches warm. No builds/tests ran concurrently with this benchmark. All 20 complete retained snapshot hashes (IDs, order and scores) matched.

| Backend milliseconds | Old | New |
| --- | ---: | ---: |
| Mean total | 557.60 | 548.72 |
| Median total | 536.92 | 516.47 |
| Mean fusion/filter stage | 211.10 | 182.41 |
| Range total | 488–770 | 474–859 |

The end-to-end backend gain is modest and not uniform; the slower new maximum prevents any universal speed claim. These numbers exclude native UI rendering, request queueing and cold model initialization. The startup test proves removal of an ordering dependency, not an observed native-window launch time.

## Release

Candidate: `portable-candidates/startup-policy-20260923-v23/SFX Desk Personal`.
Both official launchers now target this candidate; no running application was restarted.

- Packaged source parity: all 27 checked modules match current source (`.cache/v23-package-parity.log`).
- Packaged full/progressive parity and legacy compatibility passed: `.cache/progressive-package-qa-625b1ab070/report.json`, exact total 9999, clean exit 0. Legacy ANN coverage in this test does not change the default exact search.
- Packaged GPU indexing/Chinese search passed: `.cache/gpu-worker-qa-9a839fe01d/report.json`, two valid files completed, one corrupt file skipped, native exact translation math enabled, clean exit 0.
- `.cache/v23-release/manifest.json` inventories 381 files. The data-location sidecar hash remains `45FB350885E2D28C6053DD9B4219744238B12BA0607865055675D7EF78001520`.
- Native desktop visual/click-to-render acceptance has not been performed. These checks do not claim a measured instant cold launch.

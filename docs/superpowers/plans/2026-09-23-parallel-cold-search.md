# Parallel cold search

Goal: overlap independent model preparation on an uncached Chinese semantic request; preserve exact results, cache-hit shortcuts and full exit.

1. Completed: test uncached overlap, cache-hit shortcuts, bounded admission and shutdown joining.
2. Completed: add an opt-in native CPU bridge and bounded concurrent translation loading; preserve serial default, exact outputs and full exit.
3. Completed: alternate four fresh-process pairs with empty query caches and verify full snapshot identity; translation regression passed (57 tests). See `docs/verification/2026-09-28-native-cold-search.md` for boundaries and slow samples.
4. Deferred: package/release gates remain unverified. Keep v25 formal entry unchanged; the experiment takes 2.75–3.21 seconds in the latest source run, not one second.

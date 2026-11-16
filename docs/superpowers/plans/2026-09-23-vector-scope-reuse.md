# Complete-search vector scope reuse

User requirement: continue reducing latency without approximate recall, changed scores or changed result order.

1. Complete: identify repeated searchsorted membership work in generation selection and scoring, including two calculations per warm generation per request.
2. Complete: cache read-only selected mapping positions under exact sorted scope bytes, generation ID and full mapping identity. Bound accounted payload to 16 MiB and entries to 32. Retire/clear invalidates selections; every relevant matrix still passes existing file checks and every query computes its own scores.
3. Complete: run invalidation/cancellation/budget tests and full snapshot parity; alternate cache enabled/disabled in one warmed isolated service to separate local load variation from benefits.
4. Complete: package and verify v22, promote only after gates, preserving the running app, production catalog and original audio.

Non-goals: approximate candidates, score caching across different queries, changed arithmetic, new model providers, or claiming native end-to-end UI timing from backend tests. UI, encoding and cold startup remain separate optimization opportunities.

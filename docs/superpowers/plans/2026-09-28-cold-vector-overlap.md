# Cold vector preparation

Keep exact scoring, existing generation validation and complete shutdown. Do not change model weights, ranking, or use approximate results. One service-owned preparation thread loads bounded active vector mappings during uncached Chinese translation using its own catalog transaction. Foreground retrieval still validates current generations; preparation failures fall back to existing loading. No worker remains after close.

1. Completed: profile model loading and reject inconsistent no-spin experiment.
2. Completed: bounded independent mapping preparation and joined shutdown; 66 regression tests pass.
3. Completed: four alternating fresh-process comparisons preserve complete result snapshot hashes; cold queries take 2.30–2.74 seconds. One-second cold-start goal remains unmet.
4. Completed: v27 build, archive/source parity, packaged exact comparisons, progressive lifecycle and GPU/corrupt-audio checks passed. Formal launchers select v27; v26 and launcher backups remain. Stable subsecond cold search is not achieved; see the verification report for the retained slow samples and remaining bottlenecks.

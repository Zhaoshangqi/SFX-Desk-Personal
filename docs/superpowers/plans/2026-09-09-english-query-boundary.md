# Exact English screenshot investigation

The new screenshot belongs to the mint personal app, uses hybrid mode, and shows `The spiders fire` without a final period. It is not a controlled original SoundSeeker capture. Preserve existing packages, source audio, original installation/index, and live personal profile; diagnostics use existing E snapshots read-only.

| Step | Status | Evidence required |
|---|---|---|
| Reproduce exact English screenshot | completed | Exact no-period input reproduces firework/samurai/lizard leaders; zero keyword matches; pure semantic and hybrid Top16 equal. Period/case controls show large embedding/rank differences |
| Trace first divergent boundary | completed | Wrong leaders originate in raw model/vector similarity, before keyword fusion. Lowercasing alone still fails saved-reference agreement; native CJK transform skips ASCII and uppercase cleanup is conditional. No evidence supports a blanket casing fix |
| Verify outcome and remaining gaps | completed | Diagnostic exit0 asserts all16 prefixes and semantic/hybrid identity.1530 app/worker hashes remain unchanged; no production fix shipped. Fresh original history lacks the no-period query; requested controlled original capture. Relevance acceptance remains failed |

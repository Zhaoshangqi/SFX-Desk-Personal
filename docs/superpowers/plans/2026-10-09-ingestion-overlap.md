# Full-ingestion overlap investigation

User requests repeated experiments and an effective solution, preserving full-window analysis and existing results. Optimize the measured end-to-end path rather than model-only timing. Production is unchanged until full-flow and packaged safety gates pass.

- [x] Inspect full-ingestion evidence: GPU calls, long audio, CPU metadata/UCS and durable commits are interleaved; many model-only candidates already rejected.
- [x] Test and implement one bounded GPU producer overlapping the original independent-window inference with foreground source validation, UCS and durable commits. Models and math are unchanged; investigation opt-in only.
- [x] Real local and network full-ingestion ABBA: ahead producer rejected. Local cold-run effect is not a stable gain; network producer is 3.14% slower. All vector/metadata/UCS results remain exact, source signatures unchanged.
- [x] Build the previously validated pipeline/status-reader changes into a frozen candidate. Both ABBA and BAAB show approximately31% elapsed reduction versus the verified installed baseline, with exact stored vectors/metadata/UCS. Packaged pause/resume, corrupt skip, incremental scan and general RPC acceptance pass; rejected producer is excluded.
- [x] Deliver CRC/hash/inventory-qualified worker-only upgrade ZIP and document actual measurement/deployment boundaries. Formal deployment and user whole-library testing are explicitly deferred; production libraries/indices are unchanged.

Approaches: original-shape merged execution was rejected on speed; bounded producer overlap avoids changing floating arithmetic; compiled runtime remains higher-risk independent research. Selected overlap is limited to one active batch and one ready batch, with unchanged decode depth4 and durable commits. No tensor batching, approximation, shortened audio, reduced precision or persistent AI process.

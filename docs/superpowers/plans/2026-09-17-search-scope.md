# Search scope vector loading

- Completed: live blocked query sampled inside NumPy memmap from VectorSearchCache._load; production catalog has 5042 active generations, 238142 vector rows.
- Completed: regression tests reproduced unrelated generation loading and empty-scope loading.
- Completed: restrict vector loading to generations containing allowed file IDs, retaining existing scoring and validation for relevant generations.
- Completed: 81 regression tests passed, read-only SoundMorph vector retrieval measured 1.678/1.171 seconds; separate v5 GPU package passed real CUDA synthetic/corrupt-audio smoke validation.
- Completed: user-approved normal close of v4 and launch of v5; desktop PID 96868, worker PID 102716, ready event at 2026-09-17T02:42:35Z. No automatic scan resume. User end-to-end search acceptance remains pending.

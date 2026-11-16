from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import numpy as np

from sfx_model_kit.runtime import normalize_rows


def embed_rolling_windows(runtime, windows, workers):
    session = runtime.audio_session
    checkpoint = getattr(runtime, 'background_checkpoint', lambda: None)
    embeddings = []
    spans = []

    def infer(window):
        return session.run(['audio_embedding'], {'waveform': window[None, :]})[0][0]

    if getattr(runtime, '_audio_parallel_warmed_session', None) is not session:
        checkpoint()
        first = next(windows, None)
        if first is None:
            return normalize_rows(np.asarray(embeddings, dtype=np.float32)), spans
        start, end, window = first
        embeddings.append(infer(window))
        spans.append((start, end))
        runtime._audio_parallel_warmed_session = session
    pending = {}
    finished = {}
    position = 0
    exhausted = False
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sfx-rolling-benchmark') as executor:
        try:
            while pending or not exhausted:
                checkpoint()
                while len(pending) < workers and not exhausted:
                    checkpoint()
                    item = next(windows, None)
                    if item is None:
                        exhausted = True
                        break
                    start, end, window = item
                    pending[executor.submit(infer, window)] = (position, start, end)
                    position += 1
                if not pending:
                    break
                done, _ = wait(pending, timeout=.05, return_when=FIRST_COMPLETED)
                checkpoint()
                for future in done:
                    index, start, end = pending.pop(future)
                    finished[index] = (future.result(), start, end)
        finally:
            for future in pending:
                future.cancel()
    for index in range(position):
        embedding, start, end = finished[index]
        embeddings.append(embedding)
        spans.append((start, end))
    return normalize_rows(np.asarray(embeddings, dtype=np.float32)), spans

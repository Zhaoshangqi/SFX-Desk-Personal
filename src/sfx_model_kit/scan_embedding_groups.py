from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import islice, takewhile
import os
from pathlib import Path

from .audio import iter_model_windows
from .runtime import normalize_rows
from .gpu_components import network_sources


class ScanEmbeddingGroups:
    def __init__(self, runtime, rows, checkpoint, fatal_errors=(MemoryError,)):
        self.runtime = runtime
        self.rows = rows
        self.checkpoint = checkpoint
        self.fatal_errors = fatal_errors
        self.position = 0
        self.cache = {}

    @staticmethod
    def eligible(row):
        return 0 < (row.get('duration_ms') or 0) <= 10000 and 0 < row['size_bytes'] <= 16 * 1024 * 1024

    @staticmethod
    def validate(row):
        stat = Path(row['path']).stat()
        if (stat.st_size, stat.st_mtime_ns) != (row['size_bytes'], row['modified_ns']):
            raise ValueError('Audio source changed during grouped inference')

    def get(self, row):
        self.checkpoint()
        path = row['path']
        if path not in self.cache:
            self.cache.clear()
            while self.position < len(self.rows) and self.rows[self.position]['path'] != path:
                self.position += 1
            if self.position == len(self.rows):
                raise ValueError('Grouped inference order mismatch')
            if not self.eligible(row):
                self.position += 1
                return self.runtime.embed_audio(path)
            self._fill()
        result = self.cache.pop(path)
        if isinstance(result, Exception):
            raise result
        self.validate(row)
        return result

    def _fill(self):
        workers = min(16, max(1, getattr(self.runtime, 'scan_group_workers', getattr(self.runtime, 'audio_window_workers', 4))))
        candidates = tuple(takewhile(self.eligible, islice(self.rows, self.position, self.position + workers)))
        parallel = os.environ.get('SFX_SCAN_GROUP_STAT_WORKERS', '1') == '4' and network_sources(row['path'] for row in candidates)
        with ExitStack() as stack:
            executor = stack.enter_context(ThreadPoolExecutor(max_workers=4, thread_name_prefix='sfx-group-stat')) if parallel else None
            before_checks = {row['path']: executor.submit(self.validate, row) for row in candidates} if executor else {}
            self._fill_checked(workers, before_checks, executor)

    def _fill_checked(self, workers, before_checks, executor):
        windows, selected = [], []
        after_checks = []
        prefetch = self.runtime._audio_prefetch
        for _ in range(workers):
            if self.position == len(self.rows):
                break
            row = self.rows[self.position]
            if not self.eligible(row):
                break
            self.checkpoint()
            self.position += 1
            try:
                if executor is None:
                    self.validate(row)
                else:
                    before_checks[row['path']].result()
                waveform, rate = prefetch.take(row['path'])
                self.checkpoint()
                prepared = list(islice(iter_model_windows(waveform, rate), 2))
                after_check = executor.submit(self.validate, row) if executor else None
                if executor is None:
                    self.validate(row)
                if len(prepared) != 1:
                    if after_check is not None:
                        after_check.result()
                    self.cache[row['path']] = self.runtime.embed_waveform(waveform, rate)
                    self.validate(row)
                    break
                selected.append(row)
                windows.append(prepared[0])
                after_checks.append(after_check)
            except self.fatal_errors:
                raise
            except Exception as error:
                prefetch.discard(row['path'])
                self.cache[row['path']] = error.with_traceback(None)
        if executor is not None:
            verified_rows, verified_windows = [], []
            for row, window, after_check in zip(selected, windows, after_checks, strict=True):
                self.checkpoint()
                try:
                    after_check.result()
                    verified_rows.append(row)
                    verified_windows.append(window)
                except self.fatal_errors:
                    raise
                except Exception as error:
                    self.cache[row['path']] = error.with_traceback(None)
            selected, windows = verified_rows, verified_windows
        if not windows:
            return
        self.checkpoint()
        try:
            vectors, _ = self.runtime._embed_parallel_windows(iter(windows), workers)
            if len(vectors) != len(windows):
                raise ValueError('Grouped inference returned an incorrect window count')
            for row, vector in zip(selected, vectors, strict=True):
                self.cache[row['path']] = normalize_rows(vector)
        except self.fatal_errors:
            raise
        except Exception:
            for row, window in zip(selected, windows, strict=True):
                self.checkpoint()
                try:
                    vectors, _ = self.runtime._embed_parallel_windows(iter([window]), 1)
                    if len(vectors) != 1:
                        raise ValueError('Grouped inference returned an incorrect window count')
                    self.cache[row['path']] = normalize_rows(vectors[0])
                except self.fatal_errors:
                    raise
                except Exception as error:
                    self.cache[row['path']] = error.with_traceback(None)

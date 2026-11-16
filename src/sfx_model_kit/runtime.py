from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, wait
from itertools import islice
import logging
import os
from pathlib import Path
from threading import Lock
from typing import Sequence

import numpy as np
import onnxruntime as ort
import tokenizers
from tokenizers import Tokenizer

from .audio import iter_model_windows, load_audio_mono
from .paths import ModelPaths, resolve_model_root
from .gpu_components import prepare_audio_gpu
from .request_context import checkpoint
from .text_embedding_restart import TextEmbeddingRestart
from .prepared_sessions import cpu_session


TEXT_SEQUENCE_LENGTH = 77
TEXT_PAD_ID = 1
EMBEDDING_DIMENSION = 512
TEXT_CACHE_MAX_CHARACTERS = 4096


def normalize_rows(values: np.ndarray) -> np.ndarray:
    matrix = np.asarray(values, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix[None, :]
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    normalized = matrix / np.clip(norms, 1e-12, None)
    return np.ascontiguousarray(normalized, dtype=np.float32)


class ClapRuntime:
    """Cache exact ordered text requests without changing inference batch shape.

    Capacity counts retained text rows, including duplicates; zero disables caching.
    Requests over 4096 total characters bypass the cache to bound retained keys.
    Optional text_cache_path persists exact batches without eager text-session
    initialization. None retains the existing memory-only behavior.
    """

    def __init__(
        self,
        model_root: str | Path | None = None,
        providers: Sequence[str] | None = None,
        intra_op_threads: int | None = None,
        *,
        text_cache_capacity: int = 128,
        text_cache_path: str | Path | None = None,
        audio_window_workers: int = 1,
    ) -> None:
        if isinstance(audio_window_workers, bool) or not isinstance(audio_window_workers, int) or not 1 <= audio_window_workers <= 16:
            raise ValueError("audio_window_workers must be an integer between 1 and 16")
        self.audio_window_workers = audio_window_workers
        if (
            isinstance(text_cache_capacity, bool)
            or not isinstance(text_cache_capacity, int)
            or text_cache_capacity < 0
        ):
            raise ValueError("text_cache_capacity must be a non-negative integer")
        self.paths = ModelPaths.from_root(resolve_model_root(model_root))
        self.paths.validate()
        self.providers = self._select_providers(providers)
        self.text_providers = self.providers if providers is not None else ["CPUExecutionProvider"]
        self.session_options = ort.SessionOptions()
        self.session_options.log_severity_level = 3
        if intra_op_threads is not None:
            self.session_options.intra_op_num_threads = intra_op_threads
        self._audio_session: ort.InferenceSession | None = None
        self._text_session: ort.InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None
        self._text_cache_capacity = text_cache_capacity
        self._text_cache: OrderedDict[tuple[str, ...], np.ndarray] = OrderedDict()
        self._text_cache_rows = 0
        self._text_lock = Lock()
        self._text_restart = None
        if text_cache_path is not None and text_cache_capacity:
            self._text_restart = TextEmbeddingRestart(
                text_cache_path, self.paths.text_encoder, self.paths.text_tokenizer,
                self._text_cache_policy, checkpoint_fn=self._text_checkpoint,
            )

    def _text_cache_policy(self):
        return dict(sequence_length=TEXT_SEQUENCE_LENGTH, pad_id=TEXT_PAD_ID,
                    embedding_dimension=EMBEDDING_DIMENSION, providers=list(self.text_providers),
                    intra_op_threads=self.session_options.intra_op_num_threads,
                    ort_version=ort.__version__, tokenizers_version=tokenizers.__version__,
                    normalization='normalize_rows-float32-clip-1e-12-v1', pad_token='<pad>')

    def _text_checkpoint(self):
        checkpoint()

    @contextmanager
    def _text_request_lock(self):
        while True:
            self._text_checkpoint()
            background_checkpoint = getattr(self, 'background_checkpoint', None)
            if background_checkpoint is not None:
                background_checkpoint()
            self._text_checkpoint()
            if self._text_lock.acquire(timeout=.05):
                break
        try:
            self._text_checkpoint()
            yield
        finally:
            self._text_lock.release()

    def _remember_text(self, cache_key, normalized):
        cached = normalized.copy()
        while self._text_cache_rows + len(cache_key) > self._text_cache_capacity:
            evicted_key = self._text_cache.popitem(last=False)[0]
            self._text_cache_rows -= len(evicted_key)
        self._text_cache[cache_key] = cached
        self._text_cache_rows += len(cache_key)

    @staticmethod
    def _select_providers(providers: Sequence[str] | None) -> list[str]:
        available = ort.get_available_providers()
        visibility = os.environ.get('CUDA_VISIBLE_DEVICES')
        if visibility is not None and visibility.strip() in ('', '-1'):
            available = [provider for provider in available if provider != 'CUDAExecutionProvider']
        if providers is not None:
            selected = [provider for provider in providers if provider in available]
            if not selected:
                raise ValueError(
                    f"None of the requested providers are available: {list(providers)}"
                )
            return selected
        if "CUDAExecutionProvider" in available:
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        return ["CPUExecutionProvider"]

    @property
    def audio_session(self) -> ort.InferenceSession:
        if self._audio_session is None:
            prepare_audio_gpu(self.providers)
            from .fast_audio_session import audio_session
            self._audio_session = audio_session(self.paths.audio_encoder, self.session_options, self.providers, ort.InferenceSession)
            if "CUDAExecutionProvider" in self.providers:
                logging.getLogger(__name__).warning("CLAP audio actual providers: %s; TF32 disabled", self._audio_session.get_providers())
        return self._audio_session

    @property
    def text_session(self) -> ort.InferenceSession:
        if self._text_session is None:
            self._text_session = cpu_session(
                str(self.paths.text_encoder),
                options=self.session_options,
                providers=self.text_providers,
            )
        return self._text_session

    @property
    def tokenizer(self) -> Tokenizer:
        if self._tokenizer is None:
            tokenizer = Tokenizer.from_file(str(self.paths.text_tokenizer))
            tokenizer.enable_truncation(max_length=TEXT_SEQUENCE_LENGTH)
            tokenizer.enable_padding(
                length=TEXT_SEQUENCE_LENGTH,
                pad_id=TEXT_PAD_ID,
                pad_token="<pad>",
            )
            self._tokenizer = tokenizer
        return self._tokenizer

    def prepare_text(self) -> None:
        """Initialize lazy text components even when a warm query hits disk.

        Native initialization is not preemptible; cancellation is checked around
        each component. Background admission happens before acquiring the lock.
        """
        with self._text_request_lock():
            if self._text_restart is not None:
                self._text_restart.check_binding()
            self._text_checkpoint()
            self.tokenizer
            self._text_checkpoint()
            self.text_session
            self._text_checkpoint()
            if self._text_restart is not None:
                self._text_restart.check_binding()

    def embed_text(self, texts: str | Sequence[str]) -> np.ndarray:
        try:
            text_items = [texts] if isinstance(texts, str) else list(texts)
        except TypeError as error:
            raise ValueError("texts must contain at least one string") from error
        if not text_items or any(not isinstance(text, str) for text in text_items):
            raise ValueError("texts must contain at least one string")
        cacheable = (
            len(text_items) <= self._text_cache_capacity
            and sum(len(text) for text in text_items) <= TEXT_CACHE_MAX_CHARACTERS
        )
        cache_key = tuple(text_items)
        if cacheable and self._text_restart is not None and self._text_lock.locked():
            saved = self._text_restart.get(cache_key)
            if saved is not None:
                self._text_checkpoint()
                return saved
        with self._text_request_lock():
            restart = self._text_restart
            if restart is not None:
                restart.check_binding()
            if cacheable:
                cached = self._text_cache.get(cache_key)
                if cached is not None:
                    self._text_cache.move_to_end(cache_key)
                    result = cached.copy()
                    if restart is not None:
                        restart.check_binding()
                    self._text_checkpoint()
                    return result
                if restart is not None:
                    saved = restart.get(cache_key)
                    if saved is not None:
                        self._text_checkpoint()
                        self._remember_text(cache_key, saved)
                        return saved
            self._text_checkpoint()
            if restart is not None:
                restart.check_binding()
            encodings = self.tokenizer.encode_batch(text_items)
            self._text_checkpoint()
            input_ids = np.asarray([encoding.ids for encoding in encodings], dtype=np.int64)
            attention_mask = np.asarray(
                [encoding.attention_mask for encoding in encodings], dtype=np.int64
            )
            embeddings = self.text_session.run(
                ["text_embedding"],
                {"input_ids": input_ids, "attention_mask": attention_mask},
            )[0]
            self._text_checkpoint()
            normalized = normalize_rows(embeddings)
            if restart is not None:
                restart.check_binding()
            if (
                cacheable
                and normalized.shape == (len(text_items), EMBEDDING_DIMENSION)
                and np.isfinite(normalized).all()
            ):
                if restart is not None:
                    restart.put(cache_key, normalized)
                self._text_checkpoint()
                self._remember_text(cache_key, normalized)
            self._text_checkpoint()
            return normalized

    def embed_waveform_windows(
        self,
        waveform: np.ndarray,
        sample_rate: int,
        hop_seconds: float = 5.0,
    ) -> tuple[np.ndarray, list[tuple[float, float]]]:
        embeddings: list[np.ndarray] = []
        spans: list[tuple[float, float]] = []
        windows = iter_model_windows(
            waveform, sample_rate, hop_seconds=hop_seconds
        )
        workers = getattr(self, 'audio_window_workers', 1)
        if workers > 1 and 'CUDAExecutionProvider' in self.audio_session.get_providers():
            return self._embed_parallel_windows(windows, workers)
        for start_seconds, end_seconds, window in windows:
            background_checkpoint = getattr(self, "background_checkpoint", None)
            if background_checkpoint is not None:
                background_checkpoint()
            embedding = self.audio_session.run(
                ["audio_embedding"], {"waveform": window[None, :]}
            )[0]
            embeddings.append(embedding[0])
            spans.append((start_seconds, end_seconds))
        return normalize_rows(np.asarray(embeddings, dtype=np.float32)), spans

    def _embed_parallel_windows(self, windows, workers):
        session = self.audio_session
        embeddings = []
        spans = []
        checkpoint_fn = getattr(self, 'background_checkpoint', lambda: None)
        def infer(window):
            return session.run(['audio_embedding'], {'waveform': window[None, :]})[0][0]
        if getattr(self, '_audio_parallel_warmed_session', None) is not session:
            checkpoint_fn()
            first = next(windows, None)
            if first is None:
                return normalize_rows(np.asarray(embeddings, dtype=np.float32)), spans
            start, end, window = first
            embeddings.append(infer(window))
            spans.append((start, end))
            self._audio_parallel_warmed_session = session
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='sfx-window') as executor:
            while True:
                checkpoint_fn()
                batch = list(islice(windows, workers))
                if not batch:
                    break
                if len(batch) == 1:
                    start, end, window = batch[0]
                    checkpoint_fn()
                    embeddings.append(infer(window))
                    spans.append((start, end))
                    continue
                pending = []
                try:
                    for start, end, window in batch:
                        checkpoint_fn()
                        pending.append((start, end, executor.submit(infer, window)))
                    for start, end, future in pending:
                        while not future.done():
                            checkpoint_fn()
                            wait([future], timeout=.05)
                        checkpoint_fn()
                        embeddings.append(future.result())
                        spans.append((start, end))
                finally:
                    for _, _, future in pending:
                        future.cancel()
        return normalize_rows(np.asarray(embeddings, dtype=np.float32)), spans

    def embed_waveform(
        self,
        waveform: np.ndarray,
        sample_rate: int,
        aggregation: str = "mean",
        hop_seconds: float = 5.0,
    ) -> np.ndarray:
        embeddings, _ = self.embed_waveform_windows(
            waveform, sample_rate, hop_seconds=hop_seconds
        )
        if aggregation == "first":
            return embeddings[:1]
        if aggregation != "mean":
            raise ValueError("aggregation must be 'mean' or 'first'")
        return normalize_rows(embeddings.mean(axis=0))

    def embed_audio(
        self,
        path: str | Path,
        aggregation: str = "mean",
        hop_seconds: float = 5.0,
    ) -> np.ndarray:
        prefetch = getattr(self, '_audio_prefetch', None)
        if prefetch is not None:
            waveform, sample_rate = prefetch.take(path)
        else:
            options = {'source_io': self.source_io} if getattr(self, 'source_io', None) is not None else {}
            waveform, sample_rate = load_audio_mono(
                path, check_cancel=getattr(self, "audio_check_cancel", getattr(self, "background_checkpoint", None)), **options
            )
        return self.embed_waveform(
            waveform,
            sample_rate,
            aggregation=aggregation,
            hop_seconds=hop_seconds,
        )

    def start_audio_prefetch(self, paths, *, depth=None):
        from .audio_prefetch import AudioPrefetch
        session = getattr(self, '_audio_session', None)
        providers = session.get_providers() if session is not None else getattr(self, 'providers', ())
        if depth is None:
            depth = 4 if getattr(self, 'audio_window_workers', 1) > 1 and 'CUDAExecutionProvider' in providers else 2
            requested_depth = os.environ.get('SFX_SCAN_AUDIO_PREFETCH_DEPTH')
            if requested_depth in ('2', '4', '8', '16'):
                depth = int(requested_depth)
        mode = os.environ.get('SFX_SCAN_PREFETCH_RESAMPLE', 'auto')
        resample_ahead = mode == '1'
        minimum_seconds = 0
        if mode == 'auto' and 'CUDAExecutionProvider' in providers and getattr(self, 'audio_window_workers', 1) > 1:
            from .gpu_components import network_sources
            paths = tuple(paths)
            network = network_sources(paths)
            resample_ahead = not network or getattr(self, 'scan_long_audio_prefetch', True)
            minimum_seconds = 10 if network and resample_ahead else 0
        loader = self._load_resampled_audio if resample_ahead else load_audio_mono
        if getattr(self, 'source_io', None) is not None:
            from functools import partial
            loader = partial(loader, source_io=self.source_io)
        if minimum_seconds:
            from functools import partial
            loader = partial(loader, minimum_seconds=minimum_seconds)
        options = {'source_io': self.source_io} if getattr(self, 'source_io', None) is not None else {}
        self._audio_prefetch = AudioPrefetch(paths, loader, getattr(self, 'audio_check_cancel', lambda: None), depth=depth, **options)
        return self._audio_prefetch

    @staticmethod
    def _load_resampled_audio(path, *, check_cancel, minimum_seconds=0, source_io=None):
        from .audio import TARGET_SAMPLE_RATE, resample_audio
        options = {'source_io': source_io} if source_io is not None else {}
        waveform, sample_rate = load_audio_mono(path, check_cancel=check_cancel, **options)
        check_cancel()
        if waveform.size <= minimum_seconds * sample_rate:
            return waveform, sample_rate
        if waveform.size * TARGET_SAMPLE_RATE > 16 * 1024 * 1024 * sample_rate:
            return waveform, sample_rate
        prepared = resample_audio(waveform, sample_rate)
        check_cancel()
        return prepared, TARGET_SAMPLE_RATE

    @staticmethod
    def cosine_similarity(query: np.ndarray, candidates: np.ndarray) -> np.ndarray:
        query_row = normalize_rows(query)[0]
        candidate_rows = normalize_rows(candidates)
        return np.ascontiguousarray(candidate_rows @ query_row, dtype=np.float32)

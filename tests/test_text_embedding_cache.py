from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from sfx_model_kit.runtime import (
    EMBEDDING_DIMENSION,
    TEXT_PAD_ID,
    TEXT_SEQUENCE_LENGTH,
    ClapRuntime,
    normalize_rows,
)


class CountingTokenizer:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.failures_remaining = 0

    def encode_batch(self, texts: list[str]) -> list[SimpleNamespace]:
        self.calls.append(list(texts))
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise RuntimeError("tokenizer failure")
        encodings = []
        for text in texts:
            tokens = [0] + [ord(character) + 2 for character in text] + [2]
            tokens = tokens[:TEXT_SEQUENCE_LENGTH]
            padding = TEXT_SEQUENCE_LENGTH - len(tokens)
            encodings.append(
                SimpleNamespace(
                    ids=tokens + [TEXT_PAD_ID] * padding,
                    attention_mask=[1] * len(tokens) + [0] * padding,
                )
            )
        return encodings


class CountingTextSession:
    def __init__(self, model_marker: float = 1.0) -> None:
        self.calls: list[dict[str, np.ndarray]] = []
        self.model_marker = model_marker
        self.failures_remaining = 0
        self.nonfinite_next = False
        self.started: Event | None = None
        self.release: Event | None = None

    def run(self, outputs: list[str], inputs: dict[str, np.ndarray]) -> list[np.ndarray]:
        assert outputs == ["text_embedding"]
        assert set(inputs) == {"input_ids", "attention_mask"}
        input_ids = inputs["input_ids"]
        attention_mask = inputs["attention_mask"]
        assert input_ids.dtype == attention_mask.dtype == np.dtype(np.int64)
        assert input_ids.shape == attention_mask.shape
        assert input_ids.shape[1] == TEXT_SEQUENCE_LENGTH
        self.calls.append({name: values.copy() for name, values in inputs.items()})
        if self.started is not None:
            self.started.set()
        if self.release is not None and not self.release.wait(timeout=5):
            raise RuntimeError("synthetic inference was not released")
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise RuntimeError("inference failure")
        batch_size = len(input_ids)
        embeddings = np.zeros((batch_size, EMBEDDING_DIMENSION), dtype=np.float32)
        positions = np.arange(1, TEXT_SEQUENCE_LENGTH + 1, dtype=np.float32)
        embeddings[:, 0] = (input_ids * attention_mask * positions).sum(axis=1) + 1
        embeddings[:, 1] = batch_size * 13 + np.arange(batch_size)
        embeddings[:, 2] = self.model_marker
        if self.nonfinite_next:
            self.nonfinite_next = False
            embeddings[0, 0] = np.nan
        return [embeddings]


def make_runtime(model_marker: float = 1.0, **options: object) -> ClapRuntime:
    with (
        patch("sfx_model_kit.runtime.resolve_model_root", return_value=Path.cwd()),
        patch("sfx_model_kit.runtime.ModelPaths.validate"),
        patch(
            "sfx_model_kit.runtime.ort.get_available_providers",
            return_value=["CPUExecutionProvider"],
        ),
    ):
        runtime = ClapRuntime(
            providers=["CPUExecutionProvider"], intra_op_threads=1, **options
        )
    runtime._tokenizer = CountingTokenizer()
    runtime._text_session = CountingTextSession(model_marker)
    return runtime


def uncached_embedding(texts: list[str], model_marker: float = 1.0) -> np.ndarray:
    encodings = CountingTokenizer().encode_batch(texts)
    embeddings = CountingTextSession(model_marker).run(
        ["text_embedding"],
        {
            "input_ids": np.asarray([encoding.ids for encoding in encodings], dtype=np.int64),
            "attention_mask": np.asarray(
                [encoding.attention_mask for encoding in encodings], dtype=np.int64
            ),
        },
    )[0]
    return normalize_rows(embeddings)


def test_repeat_single_text_skips_tokenizer_and_inference() -> None:
    runtime = make_runtime()
    first = runtime.embed_text("metal door")

    for query in ("metal door", ["metal door"], ("metal door",)):
        repeated = runtime.embed_text(query)
        np.testing.assert_array_equal(repeated, first)
        assert repeated.shape == (1, EMBEDDING_DIMENSION)
        assert repeated.dtype == np.float32
        assert repeated.flags.c_contiguous

    assert runtime.tokenizer.calls == [["metal door"]]
    assert len(runtime.text_session.calls) == 1


def test_returned_arrays_cannot_contaminate_cached_embeddings() -> None:
    runtime = make_runtime()
    expected = uncached_embedding(["metal door"])
    first = runtime.embed_text("metal door")
    first[:] = -100
    second = runtime.embed_text("metal door")
    np.testing.assert_array_equal(second, expected)
    second[:] = 42
    third = runtime.embed_text("metal door")

    np.testing.assert_array_equal(third, expected)
    assert not np.shares_memory(first, second)
    assert not np.shares_memory(second, third)
    assert third.flags.writeable
    assert len(runtime.text_session.calls) == 1


def test_lru_hit_refreshes_recency_and_evicts_oldest_request() -> None:
    runtime = make_runtime(text_cache_capacity=2)
    for query in ("door", "wind", "door", "rain", "door", "wind"):
        np.testing.assert_array_equal(runtime.embed_text(query), uncached_embedding([query]))

    assert runtime.tokenizer.calls == [["door"], ["wind"], ["rain"], ["wind"]]
    assert len(runtime.text_session.calls) == 4


def test_capacity_counts_text_rows_including_duplicates() -> None:
    runtime = make_runtime(text_cache_capacity=3)
    runtime.embed_text("old")
    runtime.embed_text(["door", "door"])
    runtime.embed_text("new")
    runtime.embed_text(["door", "door"])
    runtime.embed_text("old")

    assert runtime.tokenizer.calls == [["old"], ["door", "door"], ["new"], ["old"]]


def test_batch_larger_than_capacity_bypasses_cache_without_evicting() -> None:
    runtime = make_runtime(text_cache_capacity=2)
    runtime.embed_text("door")
    batch = ["wind", "rain", "snow"]
    runtime.embed_text(batch)
    runtime.embed_text(batch)
    runtime.embed_text("door")

    assert runtime.tokenizer.calls == [["door"], batch, batch]


def test_oversized_text_keys_bypass_cache_without_changing_output() -> None:
    runtime = make_runtime()
    runtime.embed_text("door")
    oversized_query = "wind" * 4096
    expected = uncached_embedding([oversized_query])
    np.testing.assert_array_equal(runtime.embed_text(oversized_query), expected)
    np.testing.assert_array_equal(runtime.embed_text(oversized_query), expected)
    runtime.embed_text("door")

    assert runtime.tokenizer.calls == [["door"], [oversized_query], [oversized_query]]


def test_runtime_instances_do_not_share_cached_vectors() -> None:
    first_runtime = make_runtime(model_marker=1)
    second_runtime = make_runtime(model_marker=100_000)
    first = first_runtime.embed_text("metal door")
    second = second_runtime.embed_text("metal door")
    assert not np.array_equal(first, second)
    np.testing.assert_array_equal(first_runtime.embed_text("metal door"), first)
    np.testing.assert_array_equal(second_runtime.embed_text("metal door"), second)
    assert len(first_runtime.text_session.calls) == 1
    assert len(second_runtime.text_session.calls) == 1


def test_mixed_hits_misses_preserve_batch_shape_order_and_duplicates() -> None:
    runtime = make_runtime()
    singleton = runtime.embed_text("door")
    runtime.embed_text("wind")
    batch = ["wind", "rain", "door", "rain"]
    expected = uncached_embedding(batch)
    assert not np.array_equal(singleton[0], expected[2])
    actual = runtime.embed_text(batch)
    np.testing.assert_array_equal(actual, expected)
    actual[:] = 0
    np.testing.assert_array_equal(runtime.embed_text(tuple(batch)), expected)
    np.testing.assert_array_equal(runtime.embed_text("door"), singleton)

    assert runtime.tokenizer.calls == [["door"], ["wind"], batch]
    assert [len(call["input_ids"]) for call in runtime.text_session.calls] == [1, 1, 4]


def test_reordered_batches_have_distinct_cache_keys() -> None:
    runtime = make_runtime()
    forward = ["door", "wind"]
    reverse = ["wind", "door"]
    for batch in (forward, reverse, forward, reverse):
        np.testing.assert_array_equal(runtime.embed_text(batch), uncached_embedding(batch))

    assert runtime.tokenizer.calls == [forward, reverse]


def test_mutating_input_list_does_not_change_existing_cache_key() -> None:
    runtime = make_runtime()
    batch = ["door", "wind"]
    expected = runtime.embed_text(batch)
    batch[0] = "rain"
    np.testing.assert_array_equal(runtime.embed_text(batch), uncached_embedding(batch))
    np.testing.assert_array_equal(runtime.embed_text(["door", "wind"]), expected)

    assert runtime.tokenizer.calls == [["door", "wind"], ["rain", "wind"]]


@pytest.mark.parametrize("failure_stage", ["tokenizer", "inference"])
def test_errors_are_retried_and_do_not_evict_successful_entries(failure_stage: str) -> None:
    runtime = make_runtime(text_cache_capacity=1)
    previous = runtime.embed_text("door")
    component = runtime.tokenizer if failure_stage == "tokenizer" else runtime.text_session
    component.failures_remaining = 1

    with pytest.raises(RuntimeError, match=f"{failure_stage} failure"):
        runtime.embed_text("wind")
    np.testing.assert_array_equal(runtime.embed_text("door"), previous)
    np.testing.assert_array_equal(runtime.embed_text("wind"), uncached_embedding(["wind"]))
    np.testing.assert_array_equal(runtime.embed_text("wind"), uncached_embedding(["wind"]))

    assert runtime.tokenizer.calls == [["door"], ["wind"], ["wind"]]
    assert len(runtime.text_session.calls) == (2 if failure_stage == "tokenizer" else 3)


def test_nonfinite_results_are_not_cached() -> None:
    runtime = make_runtime()
    runtime.text_session.nonfinite_next = True
    assert not np.isfinite(runtime.embed_text("door")).all()
    np.testing.assert_array_equal(runtime.embed_text("door"), uncached_embedding(["door"]))
    np.testing.assert_array_equal(runtime.embed_text("door"), uncached_embedding(["door"]))
    assert len(runtime.text_session.calls) == 2


@pytest.mark.parametrize("shape", [(2, EMBEDDING_DIMENSION), (1, EMBEDDING_DIMENSION * 2)])
def test_unexpected_output_shapes_are_not_retained_in_row_bounded_cache(
    shape: tuple[int, int],
) -> None:
    runtime = make_runtime()
    malformed = np.ones(shape, dtype=np.float32)
    with patch.object(runtime.text_session, "run", return_value=[malformed]):
        np.testing.assert_array_equal(runtime.embed_text("door"), normalize_rows(malformed))

    np.testing.assert_array_equal(runtime.embed_text("door"), uncached_embedding(["door"]))
    np.testing.assert_array_equal(runtime.embed_text("door"), uncached_embedding(["door"]))
    assert len(runtime.text_session.calls) == 1


@pytest.mark.parametrize("invalid", [[], (), ["door", None], ["door", 3], [b"door"], None, 3])
def test_invalid_text_input_is_rejected_before_tokenizer_or_inference(invalid: object) -> None:
    runtime = make_runtime()
    with pytest.raises(ValueError, match="texts must contain at least one string"):
        runtime.embed_text(invalid)
    assert runtime.tokenizer.calls == []
    assert runtime.text_session.calls == []


def test_invalid_mixed_input_cannot_be_hidden_by_a_cache_hit() -> None:
    runtime = make_runtime()
    expected = runtime.embed_text("door")
    with pytest.raises(ValueError, match="texts must contain at least one string"):
        runtime.embed_text(["door", 3])
    np.testing.assert_array_equal(runtime.embed_text("door"), expected)
    assert runtime.tokenizer.calls == [["door"]]


def test_empty_whitespace_case_and_unicode_texts_remain_distinct() -> None:
    runtime = make_runtime()
    texts = ["", " ", "door", "Door", " door ", "关门", "e\u0301", "\u00e9"]
    for text in texts + texts:
        np.testing.assert_array_equal(runtime.embed_text(text), uncached_embedding([text]))
    assert runtime.tokenizer.calls == [[text] for text in texts]


@pytest.mark.parametrize("capacity", [-1, 1.5, "2", None, True, False])
def test_invalid_capacity_is_rejected_before_resolving_models(capacity: object) -> None:
    with patch("sfx_model_kit.runtime.resolve_model_root") as resolve_root:
        with pytest.raises(ValueError, match="text_cache_capacity must be a non-negative integer"):
            ClapRuntime(text_cache_capacity=capacity)
    resolve_root.assert_not_called()


def test_zero_capacity_disables_cache_without_changing_outputs() -> None:
    runtime = make_runtime(text_cache_capacity=0)
    for query in ("door", "door", ["door", "wind"], ["door", "wind"]):
        texts = [query] if isinstance(query, str) else query
        np.testing.assert_array_equal(runtime.embed_text(query), uncached_embedding(texts))
    assert len(runtime.tokenizer.calls) == 4
    assert len(runtime.text_session.calls) == 4


def test_concurrent_repeats_share_one_inference_and_return_independent_arrays() -> None:
    runtime = make_runtime()
    rendezvous = Barrier(5)
    runtime.text_session.started = Event()
    runtime.text_session.release = Event()

    def embed_after_barrier() -> np.ndarray:
        rendezvous.wait(timeout=5)
        return runtime.embed_text("door")

    with ThreadPoolExecutor(max_workers=4) as executor:
        pending = [executor.submit(embed_after_barrier) for worker_index in range(4)]
        try:
            rendezvous.wait(timeout=5)
            assert runtime.text_session.started.wait(timeout=5)
        finally:
            runtime.text_session.release.set()
        results = [future.result(timeout=5) for future in pending]

    for result in results:
        np.testing.assert_array_equal(result, uncached_embedding(["door"]))
    for result_index, result in enumerate(results):
        for other in results[result_index + 1:]:
            assert not np.shares_memory(result, other)
    assert runtime.tokenizer.calls == [["door"]]
    assert len(runtime.text_session.calls) == 1

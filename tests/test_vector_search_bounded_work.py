import numpy as np
import pytest

from sfx_model_kit.vector_search import GenerationMapping, VectorSearchCache
from test_vector_search_contract import catalog


class MeasuredMatrix:
    def __init__(self, rows):
        self.shape = (rows, 512)
        self.full_products = 0
        self.selected_rows = []

    def __matmul__(self, query):
        self.full_products += 1
        return np.zeros(self.shape[0], dtype=np.float32)

    def __getitem__(self, rows):
        self.selected_rows.append(len(rows))
        return np.zeros((len(rows), 512), dtype=np.float32)


def install_matrix(monkeypatch, cache, rows):
    matrix = MeasuredMatrix(rows)
    positions = np.arange(rows, dtype=np.int64)
    mapping = GenerationMapping((), positions, positions + 1)
    monkeypatch.setattr(cache, "_load", lambda connection, generation: (mapping, matrix))
    return matrix


def test_warmup_loads_mapping_without_scoring(catalog, monkeypatch):
    cache = VectorSearchCache()
    matrix = install_matrix(monkeypatch, cache, 10000)
    assert cache.search(catalog, np.zeros(512, dtype=np.float32), {1, 2}, 0) == []
    assert matrix.full_products == 0
    assert matrix.selected_rows == []


def test_small_scope_does_not_multiply_entire_large_generation(catalog, monkeypatch):
    cache = VectorSearchCache()
    matrix = install_matrix(monkeypatch, cache, 10000)
    assert cache.search(catalog, np.zeros(512, dtype=np.float32), {1, 2}, 2) == [(1, 0.0), (2, 0.0)]
    assert matrix.full_products == 0
    assert sum(matrix.selected_rows) <= 4


@pytest.mark.parametrize("size,limit", [(10000, 100), (10000, 1), (37, 20), (37, 37), (37, 0)])
def test_partial_selection_preserves_stable_tie_order(size, limit):
    values = np.random.default_rng(7).integers(-3, 4, size=size).astype(np.float32)
    actual = VectorSearchCache._top_positions(values, limit)
    expected = np.argsort(-values, kind="stable")[:limit]
    np.testing.assert_array_equal(actual, expected)

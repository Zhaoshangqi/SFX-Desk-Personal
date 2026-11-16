import numpy as np
import pytest

from sfx_model_kit.vector_search import VectorSearchCache
from test_vector_search_contract import catalog, legacy_search


def replace_score(catalog, generation_id, position, score):
    path = catalog.execute("SELECT matrix_path FROM vector_generations WHERE id=?", (generation_id,)).fetchone()[0]
    matrix = np.fromfile(path, dtype="<f4").reshape(-1, 512)
    matrix[position] = 0
    matrix[position, 0] = score
    matrix.tofile(path)
    return float(matrix[position, 0])


def unit_query():
    query = np.zeros(512, dtype=np.float32)
    query[0] = 1
    return query


@pytest.mark.parametrize("generations", [1, 2])
@pytest.mark.parametrize("score", [float("nan"), float("-inf"), float("inf"), -1.00002, 1.00002])
def test_enabled_gate_validates_scoped_raw_scores_before_ranking(catalog, generations, score):
    if generations == 1:
        catalog.execute("UPDATE vector_generations SET state='retired' WHERE id='1'")
    replace_score(catalog, "0", 0, score)
    cache = VectorSearchCache()
    query = unit_query()
    with np.errstate(invalid="ignore"), pytest.raises(ValueError, match="CLAP similarity"):
        cache.search(catalog, query, {7, 2}, 1, strict_scores=True)


@pytest.mark.parametrize("generations", [1, 2])
@pytest.mark.parametrize("score", [-1.000000238, 1.000000238])
def test_enabled_gate_preserves_raw_roundoff_values(catalog, generations, score):
    if generations == 1:
        catalog.execute("UPDATE vector_generations SET state='retired' WHERE id='1'")
    expected = replace_score(catalog, "0", 0, score)
    assert VectorSearchCache().search(catalog, unit_query(), {7}, 1, strict_scores=True) == [(7, expected)]


def test_duplicate_generation_reduction_does_not_mask_negative_roundoff(catalog):
    expected = replace_score(catalog, "0", 3, -1.000000238)
    replace_score(catalog, "1", 1, -1.000000477)
    assert VectorSearchCache().search(catalog, unit_query(), {1}, 1, strict_scores=True) == [(1, expected)]


@pytest.mark.parametrize("score", [float("nan"), float("-inf"), -1.00002, 1.00002])
def test_rejected_scores_outside_scope_do_not_poison_the_search(catalog, score):
    replace_score(catalog, "0", 0, score)
    with np.errstate(invalid="ignore"):
        result = VectorSearchCache().search(catalog, unit_query(), {2}, 1, strict_scores=True)
    assert result == legacy_search(catalog, unit_query(), {2}, 1)


@pytest.mark.parametrize("generations", [1, 2])
@pytest.mark.parametrize("score", [float("nan"), float("-inf"), -1.00002, -1.000000238])
def test_default_path_preserves_legacy_clamping_contract(catalog, generations, score):
    if generations == 1:
        catalog.execute("UPDATE vector_generations SET state='retired' WHERE id='1'")
    replace_score(catalog, "0", 0, score)
    with np.errstate(invalid="ignore"):
        result = VectorSearchCache().search(catalog, unit_query(), {7, 2}, 2)
        expected = legacy_search(catalog, unit_query(), {7, 2}, 2)
    assert result == expected

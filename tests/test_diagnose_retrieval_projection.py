import importlib.util
from functools import cache
from pathlib import Path
import sqlite3
import sys

import pytest


PROJECT = Path(__file__).resolve().parents[1]


@cache
def diagnostic():
    path = PROJECT / "scripts/diagnose_retrieval_projection.py"
    assert path.is_file(), "Isolated projection diagnostic has not been implemented"
    sys.path.insert(0, str(PROJECT / "scripts"))
    spec = importlib.util.spec_from_file_location("projection_diagnostic_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_pinned_cache_paths_are_accepted(tmp_path):
    module = diagnostic()
    with pytest.raises(PermissionError):
        module.cache_path(PROJECT / "models/model.onnx")
    with pytest.raises(PermissionError):
        module.cache_path(Path("D:/seekersuoyin/library.db"))
    assert module.cache_path(tmp_path / "copy.db") == (tmp_path / "copy.db").resolve()


def test_readonly_connection_rejects_writes_and_nonempty_sidecars(tmp_path):
    path = tmp_path / "copy.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample(value)")
        connection.execute("INSERT INTO sample VALUES ('preserved')")
    before = path.read_bytes()
    with diagnostic().read_snapshot(path) as connection:
        assert connection.execute("SELECT * FROM sample").fetchone()[0] == "preserved"
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("DELETE FROM sample")
    assert path.read_bytes() == before
    Path(str(path) + "-wal").write_bytes(b"uncheckpointed")
    with pytest.raises(ValueError, match="sidecar"):
        diagnostic().read_snapshot(path)


def test_own_expression_is_literal_prefix_and_does_not_correct_chinese():
    module = diagnostic()
    assert module.own_expression("armor") == '"armor"*'
    literal = "FPS游戏中主角修甲时铁板与衣服接触摩擦声"
    assert module.own_expression(literal) == '"' + literal + '"*'
    assert module.own_expression("metal armor") == '"metal"* AND "armor"*'


def test_fusion_uses_own_equal_rrf_and_deterministic_id_ties():
    module = diagnostic()
    assert module.fuse([3, 1], []) == [(3, 1 / 61), (1, 1 / 62)]
    assert module.fuse([], [1]) == [(1, 1 / 61)]
    fused = module.fuse([2, 1], [1, 2])
    assert fused == [(1, 1 / 61 + 1 / 62), (2, 1 / 61 + 1 / 62)]


def test_metrics_measure_reference_agreement_not_accuracy_labels():
    result = diagnostic().agreement([3, 2, 1], [1, 2, 4])
    assert result["referenceFirstRank"] == 3
    assert result["referenceOverlapAt"]["10"] == 2
    assert result["referenceRecallAt"]["10"] == pytest.approx(2 / 3)
    assert result["exactPrefixMatches"] == 1
    assert diagnostic().agreement([], [1])["referenceFirstRank"] is None


def test_semantic_gate_only_filters_and_never_invents_weights_or_fallback():
    module = diagnostic()
    assert module.restrict_semantic([4, 2, 1, 3], [3, 2, 9]) == [2, 3]
    assert module.restrict_semantic([4, 2, 1, 3], []) == []

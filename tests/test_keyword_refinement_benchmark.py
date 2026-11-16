import copy
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_keyword_refinement import verify_subset_rows
import benchmark_keyword_refinement as benchmark


def test_owned_migration_receipt_rejects_catalog_or_vector_changes():
    before = {"counts": {"availableFiles": 10}, "schemaMigrations": [[version, "old"] for version in range(1, 7)],
              "catalogInputsSha256": "a" * 64, "vectors": {"owned": {"sha256": "b" * 64}}}
    after = {**before, "schemaMigrations": before["schemaMigrations"] + [[7, "new"]]}
    assert benchmark.verify_migration_inputs(before, after)["catalogAndVectorsUnchanged"]
    for field in ("counts", "catalogInputsSha256", "vectors", "schemaMigrations"):
        changed = copy.deepcopy(after)
        changed[field] = {} if field in ("counts", "vectors") else [] if field == "schemaMigrations" else "changed"
        with pytest.raises(ValueError):
            benchmark.verify_migration_inputs(before, changed)


def test_measurement_cache_delta_counts_only_current_work():
    before = {"hits": 30, "misses": 20, "projectedRows": 20, "heavyRows": 20, "admittedRows": 20, "bypassedRows": 0}
    after = {**before, "hits": 129, "misses": 21, "projectedRows": 21, "heavyRows": 21, "admittedRows": 21}
    assert benchmark.cache_delta(before, after) == {"hits": 99, "misses": 1, "projectedRows": 1, "heavyRows": 1, "admittedRows": 1, "bypassedRows": 0}
    with pytest.raises(ValueError):
        benchmark.cache_delta(after, before)


def test_fixed_workload_rejects_a_stable_but_reduced_catalog():
    inputs = {"counts": {"availableFiles": 157738, "activeVectorFiles": 157518},
              "catalogInputsSha256": "2ab91bfb515981546daeb5918e59704124958e2aed6a93203c612ffcf8d4d129"}
    admission = {"observedCount": 157518, "eligibleIdsSha256": "88cb5b5200186199b9aef90210c14b0978bc95b7e318f27db8eddb1d2a779ab5"}
    assert benchmark.verify_fixed_workload(inputs, admission)["fixedWorkloadAccepted"]
    for changed in ({"counts": {"availableFiles": 1000, "activeVectorFiles": 1000}}, {"catalogInputsSha256": "changed"}):
        with pytest.raises(ValueError):
            benchmark.verify_fixed_workload({**inputs, **changed}, admission)
    for changed in ({"observedCount": 32}, {"eligibleIdsSha256": "changed"}):
        with pytest.raises(ValueError):
            benchmark.verify_fixed_workload(inputs, {**admission, **changed})


def test_child_proof_rejects_off_page_signature_and_binding_changes():
    rows = np.zeros(160, dtype=[("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])
    rows["id"] = np.arange(1, 161)
    parent = SimpleNamespace(rows=rows[::-1].copy(), member_signatures=b"".join(bytes([file_id]) * 32 for file_id in range(160, 0, -1)),
                             binding="parent", tree_node_id=None)
    expected = parent.rows[::2].copy()
    signatures = b"".join(bytes([int(file_id)]) * 32 for file_id in expected["id"])
    child = SimpleNamespace(rows=expected.copy(), member_signatures=signatures, parent_binding=("parent", None),
                            executed_options={"query": "metal", "mode": "keyword", "sort": "relevance", "filters": {}})
    assert benchmark.verify_child_snapshot(parent, expected, child, "metal")["fullMemberSignaturesExact"]
    damaged = bytearray(signatures)
    damaged[60 * 32] ^= 1
    for changed in ({"member_signatures": bytes(damaged)}, {"member_signatures": signatures[32:] + signatures[:32]},
                    {"member_signatures": signatures[:-1]}, {"parent_binding": ("wrong", None)},
                    {"executed_options": {**child.executed_options, "query": "wood"}}):
        invalid = SimpleNamespace(**{**vars(child), **changed})
        with pytest.raises(ValueError):
            benchmark.verify_child_snapshot(parent, expected, invalid, "metal")
    empty = SimpleNamespace(**{**vars(child), "rows": expected[:0], "member_signatures": b""})
    assert benchmark.verify_child_snapshot(parent, expected[:0], empty, "metal")["fullMemberSignaturesExact"]


def test_full_refinement_proof_rejects_off_page_order_and_score_changes():
    rows = np.zeros(160, dtype=[("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])
    rows["id"] = np.arange(1, 161)
    rows["keyword"] = np.nan
    expected = rows[::2].copy()
    assert verify_subset_rows(expected, expected.copy())["fullRowsExact"] is True
    corrupted = expected.copy()
    corrupted["semantic"][-1] = 0.4
    assert corrupted[:50].tobytes() == expected[:50].tobytes()
    with pytest.raises(ValueError):
        verify_subset_rows(expected, corrupted)
    with pytest.raises(ValueError):
        verify_subset_rows(expected, expected[::-1].copy())
    with pytest.raises(ValueError):
        verify_subset_rows(expected, expected[:-1].copy())


def test_empty_refinement_is_a_valid_complete_subset():
    rows = np.zeros(0, dtype=[("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])
    assert verify_subset_rows(rows, rows)["count"] == 0


def test_model_manifest_binds_all_model_files_and_detects_changes(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "tokenizer.json").write_text("{}", encoding="utf-8")
    (models / "weights").mkdir()
    (models / "weights" / "audio.onnx").write_bytes(b"fixture")
    before = benchmark.model_manifest(models)
    assert set(before) == {"tokenizer.json", "weights/audio.onnx"}
    assert all(len(digest) == 64 for digest in before.values())
    assert benchmark.model_manifest(models) == before
    (models / "weights" / "audio.onnx").write_bytes(b"changed")
    assert benchmark.model_manifest(models) != before


@pytest.mark.parametrize("samples,eligible", [(1, False), (19, False), (20, True)])
def test_percentile_budget_requires_twenty_samples(samples, eligible):
    timing = benchmark.timing_summary([10.0] * samples)
    assert timing["percentileAcceptanceEligible"] is eligible
    assert timing["withinKeywordBudget"] is (True if eligible else None)
    assert timing["p95Ms"] == 10
    if eligible:
        assert benchmark.timing_summary([251.0] * samples)["withinKeywordBudget"] is False


def test_parent_admission_rejects_truncated_empty_and_gated_workloads():
    rows = np.zeros(80, dtype=[("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])
    rows["id"] = np.arange(1, 81)
    response = {"total": 80, "retrieval": {"requestedMode": "all", "applied": False, "threshold": None, "semanticCandidateCount": 80, "acceptedCount": 80}}
    assert benchmark.verify_semantic_parent(rows, response, rows["id"][::-1])["expectedCount"] == 80
    for invalid in (rows[:50], rows[:0], rows.copy()):
        if len(invalid) == 80:
            invalid["semantic"][-1] = np.nan
        with pytest.raises(ValueError):
            benchmark.verify_semantic_parent(invalid, {**response, "total": len(invalid)}, rows["id"])
    with pytest.raises(ValueError):
        benchmark.verify_semantic_parent(rows, {**response, "retrieval": {**response["retrieval"], "applied": True}}, rows["id"])


def test_refinement_receipt_preserves_and_validates_complete_provenance():
    parent = {"mode": "semantic", "query": "metal door", "translatedQuery": None, "retrieval": {"requestedMode": "all"}, "personalizationMode": "neutral"}
    origin = {**parent, "personalizationPolicy": None, "referenceId": None}
    descriptor = {"version": 1, "policy": "keyword-refinement-v1", "projectionPolicy": "soundseeker-fields-native-fallback-v1", "orderPolicy": "parent", "eligibleCount": 80, "matchedCount": 61, "scoreOrigin": origin}
    response = {"scopeTotal": 80, "refinement": descriptor}
    receipt = benchmark.verify_refinement(response, parent, {}, 80, 61)
    assert receipt == descriptor and receipt is not descriptor
    for key in descriptor:
        changed = copy.deepcopy(response)
        del changed["refinement"][key]
        with pytest.raises(ValueError):
            benchmark.verify_refinement(changed, parent, {}, 80, 61)
    for changed in ({**response, "retrieval": {}}, {**response, "warning": "new degradation"}, {**response, "scopeTotal": 50}):
        with pytest.raises(ValueError):
            benchmark.verify_refinement(changed, parent, {}, 80, 61)
    changed = copy.deepcopy(response)
    changed["refinement"]["scoreOrigin"]["query"] = "unrelated"
    with pytest.raises(ValueError):
        benchmark.verify_refinement(changed, parent, {}, 80, 61)

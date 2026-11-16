import copy

import pytest

from sfx_model_kit.external_reference import validate_external_reference
from sfx_model_kit.organization import search_options


def reference():
    return {"version": 1, "fileName": "reference.wav", "sha256": "a" * 64, "modelSha256": "b" * 64,
            "embeddingSpaceId": "clap-lora-v3", "preprocessing": "clap-lora-v3-mean-10s-hop5-ffmpeg-v1",
            "durationSeconds": 1.25, "embedding": [1.0] + [0.0] * 511}


def test_reference_is_a_defensive_self_contained_vector_snapshot():
    original = reference()
    result = validate_external_reference(original)
    assert result == original
    result["embedding"][0] = 0
    assert original["embedding"][0] == 1


@pytest.mark.parametrize("field,value", [
    ("version", True), ("version", 2), ("fileName", "../secret.wav"), ("fileName", ""),
    ("sha256", "x" * 64), ("modelSha256", "b"), ("embeddingSpaceId", "other"),
    ("preprocessing", "first-window"), ("durationSeconds", 0), ("durationSeconds", 3601),
    ("durationSeconds", True), ("durationSeconds", float("nan")), ("extra", "unknown"),
    ("embedding", [0] * 512), ("embedding", [1] * 511), ("embedding", [True] + [0] * 511),
    ("embedding", [float("inf")] + [0] * 511), ("embedding", [2.] + [0] * 511),
    ("embedding", [10**400] + [0] * 511), ("durationSeconds", 10**400),
])
def test_invalid_or_incompatible_reference_rejected(field, value):
    with pytest.raises(ValueError):
        validate_external_reference({**reference(), field: value})


def test_external_options_roundtrip_and_reference_modes_are_exclusive():
    expected = {"query": "", "mode": "audio", "filters": {}, "sort": "relevance", "externalReference": reference()}
    assert search_options(copy.deepcopy(expected)) == expected
    for invalid in ({**expected, "referenceId": 3}, {**expected, "mode": "hybrid"}, {**expected, "externalReference": None}):
        with pytest.raises(ValueError):
            search_options(invalid)

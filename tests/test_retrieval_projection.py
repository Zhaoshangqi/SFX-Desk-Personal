import ast
import copy
import importlib.util
import json
from functools import cache
from pathlib import Path
import sqlite3

import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/retrieval_projection.py"
EXPECTED_FIELDS = (
    "file_name", "sm_keywords", "sm_category", "sm_subcategory",
    "derived_ucs_category", "derived_ucs_subcategory", "cls_ucs_catshort",
    "search_text", "sm_designer", "sm_recordist", "sm_description",
)


@cache
def projection_module():
    assert MODULE_PATH.is_file(), "Pure retrieval projection has not been implemented"
    spec = importlib.util.spec_from_file_location("retrieval_projection_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metadata(**overrides):
    return {"id": "source-1", **dict.fromkeys(EXPECTED_FIELDS), **overrides}


def project(record, source_id="source-1"):
    return projection_module().project_imported_retrieval(json.dumps(record), source_id=source_id)


def test_contract_is_diagnostic_and_pure():
    module = projection_module()
    assert module.PROJECTION_POLICY == "soundseeker-eleven-fields-diagnostic-v1"
    assert module.RETRIEVAL_FIELDS == EXPECTED_FIELDS
    assert module.FTS_TOKENIZER == "unicode61 remove_diacritics 2"
    imports = set()
    for node in ast.walk(ast.parse(MODULE_PATH.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
    assert imports <= {"json"}


def test_exact_order_independent_fields_and_no_normalization():
    record = metadata(**{field: f"  {field}：铠甲 Écho  " for field in EXPECTED_FIELDS})
    before = copy.deepcopy(record)
    assert project(record) == tuple(record[field] for field in EXPECTED_FIELDS)
    assert record == before


def test_null_coalesces_but_empty_does_not_fall_back():
    record = metadata(sm_keywords="", search_text="additional armor", sm_description=None,
                      ucs_description="not the observed projection", keywords="not a fallback")
    projected = dict(zip(EXPECTED_FIELDS, project(record)))
    assert projected["sm_keywords"] == ""
    assert projected["search_text"] == "additional armor"
    assert projected["sm_description"] == ""


@pytest.mark.parametrize("field", EXPECTED_FIELDS)
def test_every_observed_field_is_required(field):
    record = metadata()
    del record[field]
    with pytest.raises(ValueError, match=field):
        project(record)


@pytest.mark.parametrize("value", [False, 1, 0.25, [], {}, ["armor"]])
def test_non_text_fields_fail_closed(value):
    with pytest.raises(ValueError, match="sm_keywords"):
        project(metadata(sm_keywords=value))


@pytest.mark.parametrize("raw", [None, b"{}", "{", "[]", "null", '"text"', "{}"])
def test_unavailable_or_malformed_metadata_fails_closed(raw):
    with pytest.raises(ValueError):
        projection_module().project_imported_retrieval(raw, source_id="source-1")


@pytest.mark.parametrize("source_id", [None, "", 1, "other-source"])
def test_source_identity_must_match_preserved_metadata(source_id):
    with pytest.raises(ValueError, match="source"):
        project(metadata(), source_id=source_id)


def test_paths_and_nonprojected_fields_never_become_indexed_terms():
    module = projection_module()
    record = metadata(file_name="neutral.wav", sm_keywords="steel", search_text="armor",
                      file_path="E:/PATH_ONLY/neutral.wav", path="PATH_ONLY", parent_path="PATH_ONLY",
                      vendor="VENDOR_ONLY", library_name="COLLECTION_ONLY", cls_ucs_category="FALLBACK_ONLY")
    with sqlite3.connect(":memory:") as connection:
        connection.execute("CREATE VIRTUAL TABLE candidate USING fts5(file_id UNINDEXED, "
                           + ",".join(module.RETRIEVAL_FIELDS) + ", tokenize='" + module.FTS_TOKENIZER + "')")
        connection.execute("INSERT INTO candidate VALUES (" + ",".join("?" for _ in range(12)) + ")",
                           ("source-1", *project(record)))
        assert connection.execute("SELECT count(*) FROM candidate WHERE candidate MATCH ?", ('"armor"*',)).fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM candidate WHERE candidate MATCH ?", ('"steel"*',)).fetchone()[0] == 1
        for query in ("PATH_ONLY", "VENDOR_ONLY", "COLLECTION_ONLY", "FALLBACK_ONLY", "source-1"):
            assert connection.execute("SELECT count(*) FROM candidate WHERE candidate MATCH ?", ('"' + query + '"',)).fetchone()[0] == 0

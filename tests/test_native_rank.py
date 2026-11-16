import ast
import copy
import importlib.util
import math
from functools import cache
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/native_rank.py"


@cache
def native_module():
    assert MODULE_PATH.is_file(), "Pure native ranking module has not been implemented"
    spec = importlib.util.spec_from_file_location("native_rank_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_contract_is_available_and_pure():
    module = native_module()
    assert module.VERSION == "soundseeker-native-score-v1"
    assert module.BM25_WEIGHTS == (5, 3, 2.5, 2.5, 2.5, 2, 0, 0, 2, 1, 1, 1)
    assert module.LEXICAL_LIMIT == 2000
    assert module.TEXT_ONLY_LIMIT == 100
    imports = set()
    for node in ast.walk(ast.parse(MODULE_PATH.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
    assert imports <= {"__future__", "math", "re", "collections.abc", "typing"}


@pytest.mark.parametrize(("query", "expected"), [
    ("The spiders fire.", '"spiders" OR "fire"'),
    ("FPS", '"fps"'),
    ("Full Plate Step Walk", '"full" OR "plate" OR "step" OR "walk"'),
    ("armor", '"armor"'),
    ("", ""),
    (" \t\r\n", ""),
    ("A an the AND OR of in on at to for with by from is it as be are was were this that its", ""),
    ("wav AIFF aif flac mp3 ogg m4a wma", ""),
    ("a x 1 I", ""),
    ('"" ** --', ""),
    ('me"tal "wood" ""', '"metal" OR "wood"'),
    ('metal me"tal metal', '"metal" OR "metal"'),
    ("fire fire FIRE", '"fire"'),
    ("metal_wood metal-wood", '"metal_wood" OR "metal-wood"'),
    ("(metal) wood*", '"(metal)" OR "wood*"'),
    ("metal!wood,water.fire/air:stone;earth?wind|sand~glass·ice", '"metal" OR "wood" OR "water" OR "fire" OR "air" OR "stone" OR "earth" OR "wind" OR "sand" OR "glass" OR "ice"'),
    ("金属，木头。水、火！空气／石头：地面；风？沙｜玻璃～冰", '"金属" OR "木头" OR "水" OR "火" OR "空气" OR "石头" OR "地面" OR "风" OR "沙" OR "玻璃" OR "冰"'),
    ("蜘蛛开火", '"蜘蛛开火" OR "蜘蛛" OR "蛛开" OR "开火"'),
    ("蜘a蛛b开火", '"蜘a蛛b开火" OR "蜘蛛" OR "蛛开" OR "开火"'),
    ("蜘 蛛", '"蜘" OR "蛛"'),
    ("火a", '"火a" OR "火"'),
    ("\U00020000", ""),
    ("fire\x1cwater", '"fire\x1cwater"'),
    ("whoosh bell", '"whoosh" OR "bell" OR "swoosh" OR "swish" OR "pass by" OR "fly by" OR "air" OR "chime" OR "ring" OR "ding" OR "gong"'),
    ("impact hit", '"impact" OR "hit" OR "punch" OR "slam" OR "thud" OR "bang" OR "crash"'),
    ("movement", '"movement" OR "motion" OR "travel" OR "pass" OR "swoosh"'),
])
def test_exact_default_match_expression(query, expected):
    assert native_module().compile_semantic_terms(query) == expected


@pytest.mark.parametrize("separator", ["\u0085", "\u00a0", "\u1680", "\u2000", "\u200a", "\u2028", "\u2029", "\u202f", "\u205f", "\u3000"])
def test_native_unicode_whitespace(separator):
    assert native_module().compile_semantic_terms("metal" + separator + "wood") == '"metal" OR "wood"'


@pytest.mark.parametrize("query", [None, 123, b"fire"])
def test_query_requires_string(query):
    with pytest.raises(TypeError):
        native_module().compile_semantic_terms(query)


def test_query_rejects_invalid_utf8_surrogate():
    with pytest.raises(ValueError):
        native_module().compile_semantic_terms("\ud800")


def test_bm25_inverted_minmax_and_last_duplicate_wins():
    raw = [("duplicate", -8.0), ("middle", -4.0), ("weak", -2.0), ("duplicate", -3.0)]
    assert native_module().normalize_bm25(raw) == pytest.approx({"duplicate": 1 / 6, "middle": 1 / 3, "weak": 0})


@pytest.mark.parametrize("raw", [[], [(1, -2.0)], [(1, -2.0), (2, -2.0)], [(1, -1e-9), (2, 0.0)]])
def test_bm25_empty_or_tiny_range(raw):
    assert native_module().normalize_bm25(raw) == {file_id: 1.0 for file_id, _ in raw}


def test_bm25_strict_epsilon_boundary():
    assert native_module().normalize_bm25([(1, -math.nextafter(1e-9, math.inf)), (2, 0)]) == {1: 1.0, 2: 0.0}


def test_bm25_does_not_apply_lexical_cap_after_sql():
    raw = [(file_id, -float(file_id)) for file_id in range(2002)]
    normalized = native_module().normalize_bm25(raw)
    assert len(normalized) == 2002
    assert normalized[2001] == 1


@pytest.mark.parametrize(("semantic", "text", "expected"), [
    ([], {}, {}),
    ([("only", 0.6)], {}, {"only": 0.3}),
    ([("only", 0.6)], {"only": 0.8}, {"only": 0.7}),
    ([("only", 0.7)], {}, {"only": 0.54}),
    ([("only", 0.8)], {"only": 1}, {"only": 0.86}),
    ([("only", 0.649)], {"only": 0.85}, {"only": 0.452}),
    ([("only", 0.65)], {"only": 0.85}, {"only": 0.75}),
    ([("top", 0.8), ("low", 0.22)], {"low": 0.8}, {"top": 0.61, "low": 0.214}),
    ([("top", 0.8), ("low", 0.44)], {"low": 0.8}, {"top": 0.61, "low": 0.548}),
    ([("negative", -0.2)], {"negative": 0.5}, {"negative": 0.15}),
    ([("zero", 0.0)], {"zero": 1.0}, {"zero": 0.15}),
    ([("top", 0.8)], {"absent": 1.0}, {"top": 0.61, "absent": 0.25}),
    ([], {"absent": 0.8}, {"absent": 0.2}),
])
def test_fusion_numeric_contract(semantic, text, expected):
    result = native_module().fuse_rankings(semantic, text)
    assert dict(result) == pytest.approx(expected)
    assert [score for _, score in result] == sorted((score for _, score in result), reverse=True)


def test_alpha_maximum_uses_all_candidates_before_first_wins_deduplication():
    result = native_module().fuse_rankings([("same", 0.65), ("same", 0.8)], {"same": 0.8})
    assert result == [("same", pytest.approx(0.695))]


def test_text_trap_threshold_is_inclusive_but_not_below():
    module = native_module()
    below = dict(module.fuse_rankings([(1, 0.6)], {1: math.nextafter(0.85, 0)}))[1]
    boundary = dict(module.fuse_rankings([(1, 0.6)], {1: 0.85}))[1]
    assert below == pytest.approx(0.725)
    assert boundary == pytest.approx(0.4275)


def test_alpha_and_floor_threshold_is_inclusive():
    module = native_module()
    below = math.nextafter(0.7, 0)
    assert dict(module.fuse_rankings([(1, below)], {}))[1] == pytest.approx(0.5 * below)
    assert dict(module.fuse_rankings([(1, 0.7)], {}))[1] == pytest.approx(0.54)


def test_negative_dot_is_not_clamped_before_relative_gate():
    result = dict(native_module().fuse_rankings([(1, 0.8), (2, -0.6)], {2: 0.8}))
    assert result[2] == pytest.approx(-0.42 + 0.24 * (-0.6 / 0.44) ** 2)


def test_highest_hundred_text_only_candidates_without_capping_semantic_rows():
    semantic = [(index, 0.5) for index in range(120)]
    text = {index: index / 240 for index in range(240)}
    result = native_module().fuse_rankings(semantic, text)
    assert len(result) == 220
    assert {file_id for file_id, _ in result} == set(range(120)) | set(range(140, 240))


def test_ties_preserve_input_order_for_noncomparable_ids():
    result = native_module().fuse_rankings([("first", 0.4), (2, 0.4)], {})
    assert result == [("first", 0.2), (2, 0.2)]


def test_inputs_are_unchanged_and_iterables_are_supported():
    module = native_module()
    semantic = [("same", 0.65), ("same", 0.8)]
    raw = [("same", -2), ("other", -1)]
    text = {"same": 0.8, "other": 0.5}
    snapshot = copy.deepcopy((semantic, raw, text))
    assert module.normalize_bm25(iter(raw)) == module.normalize_bm25(raw)
    assert module.fuse_rankings(iter(semantic), text) == module.fuse_rankings(semantic, text)
    assert (semantic, raw, text) == snapshot


@pytest.mark.parametrize("nonfinite", [math.nan, math.inf, -math.inf])
def test_nonfinite_scores_are_rejected_even_in_discarded_duplicates(nonfinite):
    module = native_module()
    with pytest.raises(ValueError):
        module.normalize_bm25([(1, -2), (1, nonfinite)])
    with pytest.raises(ValueError):
        module.fuse_rankings([(1, 0.5), (1, nonfinite)], {})
    with pytest.raises(ValueError):
        module.fuse_rankings([], {1: nonfinite})


def test_nonfinite_normalization_span_is_rejected():
    with pytest.raises(ValueError):
        native_module().normalize_bm25([(1, -1e308), (2, 1e308)])

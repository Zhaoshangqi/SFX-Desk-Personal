import ast
import copy
import importlib.util
import sys
from dataclasses import FrozenInstanceError
from functools import cache
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src/sfx_model_kit/keyword_refinement.py"
ORIGINAL_FIELDS = (
    "sm_description", "sm_keywords", "sm_category", "sm_subcategory",
    "sm_designer", "sm_recordist", "ucs_category", "ucs_subcategory",
    "ucs_description", "derived_ucs_category", "derived_ucs_subcategory",
    "cls_ucs_category", "cls_ucs_catshort",
)
NATIVE_FIELDS = ("description", "keywords", "ucs_category", "ucs_subcategory")


@cache
def refinement_module():
    assert MODULE_PATH.is_file(), "Pure keyword refinement module has not been implemented"
    spec = importlib.util.spec_from_file_location("keyword_refinement_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_public_contract_and_pure_imports():
    module = refinement_module()
    assert module.REFINEMENT_POLICY == "keyword-refinement-v1"
    assert module.PROJECTION_POLICY == "soundseeker-fields-native-fallback-v1"
    assert isinstance(module.compile_keyword_query("metal"), module.KeywordQuery)
    imports = set()
    for node in ast.walk(ast.parse(MODULE_PATH.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
    assert imports <= {"__future__", "dataclasses", "re", "typing", "unicodedata"}


@pytest.mark.parametrize("query", ["", " \t\r\n", "\u00a0\u2003\ufeff\u2028\u2029"])
@pytest.mark.parametrize("text", ["", "metalWood.wav", "木门"])
def test_blank_query_matches_every_string(query, text):
    assert refinement_module().compile_keyword_query(query).matches(text) is True


@pytest.mark.parametrize("query", [
    "-wood", "-(wood OR metal)", "OR", ",，", "()", "((()))", "-",
    '""', '"   "', "‘’", "!!!", "*", "**", "met**", "m*etal", "*metal",
    "wav aif AIFF flac mp3 ogg m4a WMA", '"WAV"', "wav -wood", "(wav,flac)",
    "\u0085", "\u001c",
])
def test_nonblank_query_without_positive_atoms_never_matches(query):
    compiled = refinement_module().compile_keyword_query(query)
    assert compiled.matches("metal wood wav flac OR *metal") is False
    assert compiled.matches("") is False


def test_impossible_required_substrings_skip_word_tokenization(monkeypatch):
    module = refinement_module()

    class ForbiddenTokenizer:
        def sub(self, *args):
            pytest.fail("Impossible required substrings must not tokenize the metadata")

    monkeypatch.setattr(module, "_ASCII_CAMEL_BOUNDARY", ForbiddenTokenizer())
    assert module.compile_keyword_query("metal").matches("WoodDoor slam") is False
    assert module.compile_keyword_query("metal (wood or glass)").matches("MetalDoor slam") is False
    assert module.compile_keyword_query("wood or glass").matches("MetalDoor slam") is False


@pytest.mark.parametrize("query,text,expected", [
    ("metal wood", "metal door wood", True),
    ("metal wood", "metal door", False),
    ("metal or wood", "wood door", True),
    ("metal oR wood", "metal door", True),
    ("metal,wood", "wood door", True),
    ("metal，wood", "metal door", True),
    ("metal OR wood door", "metal gate", False),
    ("metal OR wood door", "wood door", True),
    ("metal wood OR glass", "metal glass", True),
    ("metal wood OR glass", "glass", False),
    ("(metal wood) door", "wood door", True),
    ("(metal OR wood) door", "metal gate", False),
    ("(metal OR wood) OR glass", "glass", True),
    ("metal OR (wood glass)", "glass", True),
    ("metal -(wood,glass)", "metal door", True),
    ("metal -(wood,glass)", "metal glass", False),
    ("metal -wood OR glass", "metal glass", False),
    ("metal -wood", "metal wooden", True),
    ("metal -wood*", "metal wooden", False),
    ("metal -wav", "metal.wav", True),
    ("metal AND wood", "metal wood", False),
    ("metal AND wood", "metal and wood", True),
    ("metal NOT wood", "metal wood", False),
    ("metal NOT wood", "metal not wood", True),
    ("AND", "and", True),
    ("NOT", "not", True),
    ('"OR"', "door", True),
    ("category:metal", "metal", False),
    ("category:metal", "category:metallic", True),
])
def test_groups_and_ordinary_nonoperators(query, text, expected):
    assert refinement_module().compile_keyword_query(query).matches(text) is expected


@pytest.mark.parametrize("query,text,expected", [
    ("(metal (wood) glass)", "metal glass", True),
    ("(metal (wood) glass)", "wood glass", True),
    ("(metal (wood) glass)", "metal", False),
    ("((metal) wood)", "metal wood", True),
    ("((metal) wood)", "metal", False),
    ("-(metal (wood) glass)", "glass", True),
    ("-(metal (wood) glass)", "glass wood", False),
    ("(metal wood", "wood", True),
    ("metal) wood", "metal", False),
    ("metal) wood", "metal wood", True),
    ("metal (wood", "metal", False),
    ("metal OR ) wood", "metal", False),
    ("metal OR ) wood", "metal wood", True),
    ("metal OR -wood", "metal", False),
    ("metal OR -wood", "metal wood", True),
    ("metal OR OR wood", "metal", False),
    ("metal OR OR wood", "metal wood", True),
    ("(metal -wood)", "wood", True),
    ("metal,-wood", "metal", False),
    ("metal,-wood", "metal wood", True),
    ("metal(-wood)", "metal wood", True),
    ("--wood", "--wood", False),
    ("metal --wood", "metal wood", True),
    ("metal --wood", "metal -wood", False),
    ("metal - -wood", "metal", False),
    ("metal - -wood", "metal -wood", True),
    ("metal () wood", "metal wood", True),
    ("() OR wood", "wood", True),
    ("wav OR metal wood", "metal", False),
    ("metal OR wav wood", "metal", False),
    ("metal OR wav OR wood", "wood", True),
    ("OR metal OR", "metal", True),
    ("metal -", "metal", True),
])
def test_shallow_and_malformed_syntax_keeps_client_consumption_rules(query, text, expected):
    assert refinement_module().compile_keyword_query(query).matches(text) is expected


@pytest.mark.parametrize("query,text,expected", [
    ('"metal door"', "big metal doorway", True),
    ('" metal door "', "metal doorway", True),
    ('“metal door”', "METAL DOORWAY", True),
    ('“metal door"', "metal door", True),
    ('"metal door', "metal door", True),
    ('"metal door"', "metal  door", False),
    ('"metal door"', "metalDoor", False),
    ('"metal,wood"', "wood", False),
    ('"metal,wood"', "metal,wood", True),
    ('"metal OR wood"', "metal OR wooden", True),
    ('"metal*"', "metallic", False),
    ('"metal*"', "metal*tail", True),
    ('"metal**"', "metal**tail", True),
    ('"metal"*', "metallic", True),
    ('"door"metal', "metal door", True),
    ("‘metal door’", "metal door", False),
    ("‘metal door’", "'metal door'", True),
    ("designer’s", "designer's footsteps", True),
    ('"designer’s"', "designer's footsteps", True),
    ("designer’s", "designer’s footsteps", False),
    ('metal -"wood door"', "metal wooden door", True),
    ('metal -"wood door"', "metal wood doorway", False),
])
def test_phrases_quote_normalization_and_literal_single_quotes(query, text, expected):
    assert refinement_module().compile_keyword_query(query).matches(text) is expected


@pytest.mark.parametrize("extension", ["wav", "aif", "aiff", "flac", "mp3", "ogg", "m4a", "wma"])
def test_exact_audio_extension_atoms_are_ignored_even_in_quotes(extension):
    module = refinement_module()
    assert module.compile_keyword_query(f'metal "{extension.upper()}"').matches("metal")
    assert module.compile_keyword_query(f"{extension}*").matches(f"{extension}form")
    assert module.compile_keyword_query(f".{extension}").matches(f"metal.{extension}")


@pytest.mark.parametrize("extension", ["bwf", "opus", "aac", "wave", "aifff"])
def test_other_audio_extensions_are_ordinary_atoms(extension):
    assert refinement_module().compile_keyword_query(extension).matches(f"clip.{extension}")
    assert not refinement_module().compile_keyword_query(f"metal {extension}").matches("metal")


@pytest.mark.parametrize("query,text,expected", [
    ("metal", "metallic", False),
    ("metal*", "metallic", True),
    ("metal*", "nonmetallic", False),
    ("metal", "nonmetal", False),
    ("metal", "metal_01.wav", True),
    ("metal", "metal2.wav", False),
    ("metal", "metalDoor.wav", True),
    ("door", "metalDoor.wav", True),
    ("http", "HTTPServer.wav", True),
    ("server", "HTTPServer.wav", True),
    ("httpserver", "HTTPServer.wav", False),
    ("metaldoor", "metalDoor.wav", False),
    ("door", "DOORSlam", True),
    ("2 door", "2Door.wav", True),
    ("impact", "Room2Impact.wav", True),
    ("room", "Room2Impact.wav", False),
    ("httpserver*", "HTTPServer.wav", False),
    ("12*", "1234", True),
    ("door-hit*", "outdoor-hits", True),
    ("door-hit", "door hit", False),
    ("door_hit", "door hit", False),
    ("wood", "metal-wood", True),
    ("met**", "met**", False),
    ("metal met**", "metal", True),
    ("m*etal", "m*etal", False),
    ("door", "döor", False),
    ("wood", "woodé", False),
    ("wood", "wood木", False),
    ("木", "wood木", True),
    ("开门", "木制开门声", True),
    ("开*", "木制开门声", True),
    ("㐀", "声㐀音", True),
    ("𠀀", "声𠀀音", True),
    ("é", "caféine", True),
    ("é*", "caféine", True),
    ("straße", "Straße", True),
    ("strasse", "Straße", False),
    ("straße", "STRASSE", False),
    ("ſ", "s", False),
    ("ss", "ß", False),
    ("İ", "i\u0307", True),
    ("ς", "σ", False),
    ("ΟΣ", "ος", True),
    ("é", "e\u0301", False),
    ("Ⅳ", "levelⅣsound", True),
    ("²", "power²sound", True),
    ("metal\u0085wood", "metal wood", False),
    ("metal\u0085wood", "metal\u0085wood", True),
    ("metal\ufeffwood", "metal wood", True),
])
def test_raw_substring_precheck_and_unicode_token_semantics(query, text, expected):
    assert refinement_module().compile_keyword_query(query).matches(text) is expected


def test_more_than_32_terms_are_not_silently_discarded():
    words = [f"term{index}" for index in range(40)]
    compiled = refinement_module().compile_keyword_query(" ".join(words))
    assert compiled.matches(" ".join(words))
    assert not compiled.matches(" ".join(words[:32]))
    assert not compiled.matches(" ".join(words[:-1]))


def test_length_limit_is_explicit_and_checked_before_trimming():
    module = refinement_module()
    assert module.compile_keyword_query("z" * 1024).matches("z" * 1024)
    assert module.compile_keyword_query(" " * 1024).matches("")
    for query in ("z" * 1025, " " * 1025, "metal " + " " * 1024):
        with pytest.raises(ValueError, match="1024"):
            module.compile_keyword_query(query)


@pytest.mark.parametrize("invalid", [None, 12, False, {}, [], b"metal"])
def test_query_and_match_text_require_strings(invalid):
    module = refinement_module()
    with pytest.raises(ValueError, match="query.*string"):
        module.compile_keyword_query(invalid)
    for query in ("", "metal", "-wood"):
        with pytest.raises(ValueError, match="text.*string"):
            module.compile_keyword_query(query).matches(invalid)


def test_compiled_query_is_deeply_immutable_and_reusable():
    module = refinement_module()
    compiled = module.compile_keyword_query("metal OR wood -glass")
    original_hash = hash(compiled)
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        compiled.required = ()
    assert isinstance(compiled.required, tuple)
    assert isinstance(compiled.excluded, tuple)
    assert isinstance(compiled.required[0], tuple)
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        compiled.required[0][0].value = "glass"
    assert [compiled.matches(text) for text in ("metal", "glass", "wood", "wood glass")] == [True, False, True, False]
    assert hash(compiled) == original_hash
    assert compiled == module.compile_keyword_query("metal OR wood -glass")


def test_projection_keeps_original_field_order_raw_spacing_and_live_filename():
    module = refinement_module()
    metadata = {field: f"  value{index}  " for index, field in enumerate(ORIGINAL_FIELDS)}
    metadata["file_name"] = "stale.wav"
    original = copy.deepcopy(metadata)
    fallback = {field: "fallback" for field in NATIVE_FIELDS}
    expected = " ".join(["LiveHTTPDoor.wav", *(metadata[field] for field in ORIGINAL_FIELDS)])
    assert module.keyword_text("LiveHTTPDoor.wav", metadata, fallback) == expected
    assert metadata == original
    assert fallback == {field: "fallback" for field in NATIVE_FIELDS}


@pytest.mark.parametrize("field", ORIGINAL_FIELDS)
@pytest.mark.parametrize("empty", [None, ""])
def test_any_original_field_key_selects_imported_projection_even_when_empty(field, empty):
    module = refinement_module()
    metadata = {field: empty, "description": "do not leak", "keywords": "do not leak"}
    fallback = {name: "do not leak" for name in NATIVE_FIELDS}
    assert module.keyword_text("live.wav", metadata, fallback) == "live.wav"


@pytest.mark.parametrize("field", ORIGINAL_FIELDS)
def test_every_original_field_is_searchable(field):
    module = refinement_module()
    projected = module.keyword_text("live.wav", {field: "uniqueKeyword"})
    assert module.compile_keyword_query("keyword").matches(projected)


def test_native_projection_uses_only_current_named_fallback_fields():
    module = refinement_module()
    metadata = {"description": "old description", "keywords": "old keywords", "ucs_classifier": [{"category": "hidden"}]}
    fallback = {
        "description": "current description", "keywords": "current keywords",
        "ucs_category": "Doors", "ucs_subcategory": "Wooden",
        "file_name": "stale.wav", "path": "hiddenpath", "vendor": "hiddenvendor",
    }
    assert module.keyword_text("live.wav", metadata, fallback) == "live.wav current description current keywords Doors Wooden"
    assert module.keyword_text("live.wav", metadata) == "live.wav old description old keywords"


def test_native_fallback_missing_fields_use_metadata_but_empty_values_do_not():
    module = refinement_module()
    metadata = {"description": "old description", "keywords": "metal"}
    assert module.keyword_text("live.wav", metadata, {"description": ""}) == "live.wav metal"
    assert module.keyword_text("live.wav", metadata, {"description": None}) == "live.wav metal"
    assert module.keyword_text("live.wav", {}, None) == "live.wav"


@pytest.mark.parametrize("field", [
    "path", "parent_path", "file_path", "vendor", "collection", "search_text",
    "ucs_catid", "ixml_vendor", "tags", "unknown", "sm_unlisted", "ucs_classifier",
    "derived_unknown", "cls_unknown",
])
@pytest.mark.parametrize("imported", [False, True])
def test_excluded_field_only_matches_do_not_leak_into_projection(field, imported):
    module = refinement_module()
    metadata = {field: "secret"}
    if imported:
        metadata["sm_description"] = ""
    projected = module.keyword_text("live.wav", metadata, {field: "secret"})
    assert projected == "live.wav"
    assert not module.compile_keyword_query("secret").matches(projected)


def test_excluded_structures_and_stale_filename_are_not_stringified_or_consumed():
    module = refinement_module()
    metadata = {"path": {"secret": "hidden"}, "tags": ["hidden"], "file_name": {"old": "hidden"}}
    assert module.keyword_text("live.wav", metadata) == "live.wav"
    assert module.keyword_text("live.wav", {**metadata, "sm_description": "door"}) == "live.wav door"


@pytest.mark.parametrize("invalid", [None, [], "{}", 0, False])
def test_projection_rejects_malformed_top_level_metadata(invalid):
    with pytest.raises(ValueError, match="metadata.*object"):
        refinement_module().keyword_text("live.wav", invalid)


@pytest.mark.parametrize("invalid", [[], "{}", 0, False])
def test_projection_rejects_malformed_fallback_even_for_imported_metadata(invalid):
    with pytest.raises(ValueError, match="fallback.*object"):
        refinement_module().keyword_text("live.wav", {"sm_description": "door"}, invalid)


@pytest.mark.parametrize("invalid", [None, 42, {}, [], False])
def test_projection_rejects_nonstring_live_filename(invalid):
    with pytest.raises(ValueError, match="file_name.*string"):
        refinement_module().keyword_text(invalid, {})


@pytest.mark.parametrize("invalid", [{"secret": "door"}, ["door"], 1, False, b"door"])
@pytest.mark.parametrize("field", ORIGINAL_FIELDS)
def test_projection_rejects_nonstring_original_text_fields(field, invalid):
    with pytest.raises(ValueError, match=field):
        refinement_module().keyword_text("live.wav", {field: invalid})


@pytest.mark.parametrize("invalid", [{"secret": "door"}, ["door"], 1, False, b"door"])
@pytest.mark.parametrize("field", NATIVE_FIELDS)
def test_projection_rejects_nonstring_native_fallback_text_fields(field, invalid):
    with pytest.raises(ValueError, match=field):
        refinement_module().keyword_text("live.wav", {}, {field: invalid})


@pytest.mark.parametrize("field", ["description", "keywords"])
def test_projection_rejects_nonstring_native_metadata_text_fields(field):
    with pytest.raises(ValueError, match=field):
        refinement_module().keyword_text("live.wav", {field: {"secret": "door"}})

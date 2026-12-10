import json

import pytest

from sfx_model_kit import primary_eligibility_cache as cache


@pytest.mark.parametrize("raw", [
    '{"unrelated":"long text","is_primary": 1 }',
    '{"is_primary": true}', '{"name":"field is_primary"}',
    '{"is_primary":false}', '{"is_primary":0.0}',
    '{"is_primary":-0}', '{"is_primary":1e-9999}', '{"is_primary":2e-9999}',
    r'{"is_primar\u0079":false}', '{"is_primary":1,"is_primary":false}',
    '{"is_primary":false,"is_primary":1}', '{"nested":{"is_primary":0}}',
    '{"is_primary": 0, BAD}', b'{"is_primary":0}', None,
])
def test_prefilter_matches_original_json_semantics(raw):
    try:
        doc = json.loads(raw) if raw else {}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        doc = {}
    value = doc.get("is_primary") if isinstance(doc, dict) else None
    expected = not (value is False or type(value) in (int, float) and value == 0)
    assert cache.primary_eligible(raw) is expected


def test_plain_positive_and_absent_flags_skip_json_decode(monkeypatch):
    def forbidden(*args):
        pytest.fail("Fast positive metadata should not require a JSON parse")
    monkeypatch.setattr(cache.json, "loads", forbidden)
    for raw in ('{"is_primary": 1}', '{"is_primary": true}', '{"name":"plain"}'):
        assert cache.primary_eligible(raw)

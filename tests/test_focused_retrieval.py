from sfx_model_kit.retrieval_policy import apply_retrieval_policy, apply_result_limit, normalize_retrieval_policy


FOCUSED = {"version": 1, "mode": "focused"}


def test_focused_filters_then_limits_without_changing_scores():
    assert normalize_retrieval_policy(FOCUSED) == FOCUSED
    ranked = [(number, .9) for number in range(2500)]
    filtered, diagnostics = apply_retrieval_policy(ranked, [], ranked, FOCUSED, mode="semantic", has_query=True)
    personalized = list(reversed(filtered))
    result = apply_result_limit(personalized, diagnostics, FOCUSED)
    assert result == personalized[:2000]
    assert diagnostics["matchedBeforeLimit"] == 2500
    assert diagnostics["resultLimit"] == 2000
    assert diagnostics["acceptedCount"] == 2000
    assert diagnostics["excludedCount"] == 500


def test_full_and_legacy_auto_are_not_capped():
    ranked = [(number, .9) for number in range(2500)]
    for policy in (None, {"version": 1, "mode": "all"}, {"version": 1, "mode": "auto"}):
        filtered, diagnostics = apply_retrieval_policy(ranked, [], ranked, policy, mode="semantic", has_query=True)
        assert len(apply_result_limit(filtered, diagnostics, policy)) == 2500
        assert "resultLimit" not in diagnostics


def test_browse_and_keyword_are_not_capped():
    ranked = [(number, .9) for number in range(2500)]
    for mode, has_query in (("hybrid", False), ("keyword", True)):
        filtered, diagnostics = apply_retrieval_policy(ranked, ranked, ranked, FOCUSED, mode=mode, has_query=has_query)
        assert len(apply_result_limit(filtered, diagnostics, FOCUSED)) == 2500


def test_focused_does_not_fill_empty_results():
    filtered, diagnostics = apply_retrieval_policy([(1, .1)], [], [(1, .1)], FOCUSED, mode="semantic", has_query=True)
    assert apply_result_limit(filtered, diagnostics, FOCUSED) == []

import importlib.util
import sqlite3
import struct
from pathlib import Path

import pytest


@pytest.fixture
def policy():
    return importlib.import_module("sfx_model_kit.search_personalization")


@pytest.fixture
def connection():
    database = sqlite3.connect(":memory:")
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA temp_store=MEMORY")
    database.execute("PRAGMA foreign_keys=ON")
    root = Path(__file__).resolve().parents[1]
    database.executescript((root / "desktop/src-tauri/src/db/migrations/0001_initial.sql").read_text())
    database.executescript((root / "src/sfx_model_kit/desktop_schema.sql").read_text())
    database.execute(
        "INSERT INTO libraries(id,name,root_path,created_at,updated_at) "
        "VALUES('library','Test','E:/fixture','now','now')"
    )
    database.executemany(
        "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,"
        "size_bytes,modified_ns,created_at) VALUES(?,'library',?,?,?,'wav','E:/fixture',1,1,'now')",
        [(file_id, f"E:/fixture/{file_id}.wav", f"{file_id}.wav", str(file_id)) for file_id in range(1, 9)],
    )
    database.commit()
    try:
        yield database
    finally:
        database.close()


def record_usage(connection, actions):
    connection.executemany(
        "INSERT INTO interaction_history(file_id,action,used_at) VALUES(?,?,'now')", actions
    )


def assert_unchanged(actual, original):
    assert isinstance(actual, list)
    assert [file_id for file_id, score in actual] == [file_id for file_id, score in original]
    for actual_pair, original_pair in zip(actual, original):
        assert actual_pair is original_pair
        if original_pair[1] is not None:
            assert struct.pack("!d", actual_pair[1]) == struct.pack("!d", original_pair[1])


def test_policy_exports_independent_version_name():
    module_name = "sfx_model_kit.search_personalization"
    assert importlib.util.find_spec(module_name) is not None, "Personalization policy module is missing"
    policy = importlib.import_module(module_name)
    assert policy.PERSONALIZATION_POLICY == "usage-prior-v1"


@pytest.mark.parametrize("has_usage", [False, True])
def test_neutral_preserves_exact_order_and_score_bytes_without_sql(policy, connection, has_usage):
    if has_usage:
        record_usage(connection, [(1, "export"), (3, "play")])
        connection.execute("INSERT INTO favorites(file_id) VALUES(2)")
    ranked = [(3, 1.0 / 61), (1, 1.0 / 61), (2, -0.0)]
    statements = []
    connection.set_trace_callback(statements.append)

    assert_unchanged(policy.personalize_rankings(connection, ranked, "neutral"), ranked)

    assert statements == []


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_no_usage_preserves_original_ranks_and_score_bytes(policy, connection, mode):
    ranked = [(3, 1.0 / 61), (1, 1.0 / 61), (2, -0.0)]

    assert_unchanged(policy.personalize_rankings(connection, ranked, mode), ranked)


@pytest.mark.parametrize("mode", ["neutral", "boost", "demote"])
@pytest.mark.parametrize("scores", [(None, None), (0.02, None), (None, 0.02)])
def test_any_unscored_candidate_bypasses_all_sql_and_reranking(policy, connection, mode, scores):
    record_usage(connection, [(1, "export"), (2, "copy")])
    connection.execute("INSERT INTO favorites(file_id) VALUES(2)")
    ranked = [(2, scores[0]), (1, scores[1])]
    statements = []
    connection.set_trace_callback(statements.append)

    assert_unchanged(policy.personalize_rankings(connection, ranked, mode), ranked)

    assert statements == []


@pytest.mark.parametrize("mode", ["neutral", "boost", "demote"])
def test_empty_ranking_needs_no_schema_or_sql(policy, mode):
    with sqlite3.connect(":memory:") as database:
        statements = []
        database.set_trace_callback(statements.append)

        assert policy.personalize_rankings(database, [], mode) == []

        assert statements == []


@pytest.mark.parametrize("mode", ["", "BOOST", " boost", "boost ", "unknown", None, 1, []])
@pytest.mark.parametrize("ranked", [[], [(1, None)], [(1, 0.02)], [(1, 0.02), (1, 0.01)]])
def test_invalid_mode_raises_before_sql_or_fast_paths(policy, connection, mode, ranked):
    statements = []
    connection.set_trace_callback(statements.append)

    with pytest.raises(ValueError, match="mode"):
        policy.personalize_rankings(connection, ranked, mode)

    assert statements == []


@pytest.mark.parametrize("mode", ["neutral", "boost", "demote"])
@pytest.mark.parametrize("score", [0.02, None])
def test_duplicate_candidates_are_rejected_before_sql(policy, connection, mode, score):
    ranked = [(1, score), (2, score), (1, score)]
    statements = []
    connection.set_trace_callback(statements.append)

    with pytest.raises(ValueError, match="[Dd]uplicate"):
        policy.personalize_rankings(connection, ranked, mode)

    assert statements == []
    assert ranked == [(1, score), (2, score), (1, score)]


@pytest.mark.parametrize("mode,expected_ids", [("boost", [2, 1, 3]), ("demote", [1, 3, 2])])
def test_usage_reranks_only_existing_candidates_without_mutating_input(policy, connection, mode, expected_ids):
    ranked = [(1, 1.0 / 61), (2, 1.0 / 62), (3, 1.0 / 63)]
    original = list(ranked)
    record_usage(connection, [(2, "play"), (2, "copy"), (2, "drag"), (2, "export"), (8, "export")])
    connection.execute("INSERT INTO favorites(file_id) VALUES(8)")

    result = policy.personalize_rankings(connection, ranked, mode)

    direction = 1 if mode == "boost" else -1
    assert [file_id for file_id, score in result] == expected_ids
    assert dict(result)[2] == pytest.approx((1.0 / 62) * (1 + direction * 0.15 * (8 / 13)))
    assert len(result) == len(ranked)
    assert set(dict(result)) == set(dict(ranked))
    assert next(pair for pair in result if pair[0] == 1) is ranked[0]
    assert next(pair for pair in result if pair[0] == 3) is ranked[2]
    assert_unchanged(ranked, original)


@pytest.mark.parametrize("mode,direction", [("boost", 1), ("demote", -1)])
@pytest.mark.parametrize("action,weight", [("play", 1), ("copy", 2), ("drag", 2), ("export", 3)])
def test_known_action_weights_accumulate_per_file(policy, connection, mode, direction, action, weight):
    record_usage(connection, [(1, action), (1, action)])
    score = 1.0 / 61

    result = policy.personalize_rankings(connection, [(1, score)], mode)

    usage = 2 * weight
    assert result[0][1] == pytest.approx(score * (1 + direction * 0.15 * usage / (usage + 5)))


@pytest.mark.parametrize("mode,direction", [("boost", 1), ("demote", -1)])
@pytest.mark.parametrize("actions,usage", [([], 2), (["play", "copy", "drag", "export"], 10)])
def test_favorite_adds_two_once_with_or_without_history(policy, connection, mode, direction, actions, usage):
    record_usage(connection, [(1, action) for action in actions])
    connection.execute("INSERT INTO favorites(file_id,note) VALUES(1,'note does not affect usage')")
    score = 1.0 / 61

    result = policy.personalize_rankings(connection, [(1, score)], mode)

    assert result[0][1] == pytest.approx(score * (1 + direction * 0.15 * usage / (usage + 5)))


@pytest.mark.parametrize("mode,direction", [("boost", 1), ("demote", -1)])
def test_adjustment_is_bounded_by_fifteen_percent(policy, connection, mode, direction):
    record_usage(connection, [(1, "export")] * 2000)
    connection.execute("INSERT INTO favorites(file_id) VALUES(1)")
    score = 1.0 / 61

    adjusted = dict(policy.personalize_rankings(connection, [(1, score)], mode))[1]

    assert score * 0.85 <= adjusted <= score * 1.15
    assert adjusted == pytest.approx(score * (1 + direction * 0.15 * 6002 / 6007))


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_unrelated_and_unknown_interactions_leave_no_usage_candidates_unchanged(policy, connection, mode):
    record_usage(connection, [(8, "export"), (1, "favorite"), (1, "PLAY"), (2, "delete"), (3, "preview")])
    connection.execute("INSERT INTO favorites(file_id) VALUES(8)")
    connection.execute("INSERT INTO library_favorites(library_id) VALUES('library')")
    connection.execute("INSERT INTO search_history VALUES('irrelevant','hybrid','now')")
    ranked = [(3, 1.0 / 61), (1, 1.0 / 61), (2, -0.0)]

    assert_unchanged(policy.personalize_rankings(connection, ranked, mode), ranked)


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_unknown_action_does_not_add_weight_to_known_usage(policy, connection, mode):
    record_usage(connection, [(1, "play")])
    ranked = [(1, 1.0 / 61)]
    expected = policy.personalize_rankings(connection, ranked, mode)
    record_usage(connection, [(1, "favorite"), (1, "PLAY"), (1, "cancelled_drag")])

    assert policy.personalize_rankings(connection, ranked, mode) == expected


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_adjusted_ties_are_deterministic_by_numeric_file_id(policy, connection, mode):
    record_usage(connection, [(1, "copy"), (2, "copy"), (3, "copy")])
    ranked = [(3, 1.0 / 61), (2, 1.0 / 61), (1, 1.0 / 61)]

    result = policy.personalize_rankings(connection, ranked, mode)

    assert [file_id for file_id, score in result] == [1, 2, 3]
    assert policy.personalize_rankings(connection, list(reversed(ranked)), mode) == result


@pytest.mark.parametrize("mode,direction", [("boost", 1), ("demote", -1)])
def test_adjusted_and_untouched_ties_use_file_id(policy, connection, mode, direction):
    record_usage(connection, [(2, "copy")])
    score = 1.0 / 61
    tied_score = score * (1 + direction * 0.15 * (2 / 7))
    ranked = [(2, score), (1, tied_score)]

    result = policy.personalize_rankings(connection, ranked, mode)

    assert [file_id for file_id, score in result] == [1, 2]
    assert result[0][1] == result[1][1]


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_current_usage_is_read_without_caching_committing_or_writing(policy, connection, mode):
    ranked = [(1, 1.0 / 61), (2, 1.0 / 62)]
    record_usage(connection, [(2, "copy")])
    changes = connection.total_changes

    first = policy.personalize_rankings(connection, ranked, mode)

    assert first != ranked
    assert connection.total_changes == changes
    assert connection.in_transaction
    connection.rollback()
    assert_unchanged(policy.personalize_rankings(connection, ranked, mode), ranked)
    assert not connection.in_transaction
    connection.execute("INSERT INTO favorites(file_id) VALUES(2)")
    assert policy.personalize_rankings(connection, ranked, mode) == first
    connection.execute("DELETE FROM favorites WHERE file_id=2")
    assert_unchanged(policy.personalize_rankings(connection, ranked, mode), ranked)


@pytest.mark.parametrize("mode", ["boost", "demote"])
def test_sql_is_read_only_and_bounded_to_usage_tables_not_candidate_count(policy, connection, mode):
    record_usage(connection, [(1, "play"), (8, "export")])
    connection.execute("INSERT INTO favorites(file_id) VALUES(2)")
    connection.commit()
    connection.execute("PRAGMA query_only=ON")
    connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 8)
    statements = []
    read_tables = set()

    def authorize(action, table, column, database_name, trigger):
        if action == sqlite3.SQLITE_READ:
            read_tables.add(table)
            return sqlite3.SQLITE_OK if table in {"interaction_history", "favorites"} else sqlite3.SQLITE_DENY
        if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION}:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    connection.set_authorizer(authorize)
    connection.set_trace_callback(statements.append)

    for count in (1, 1024):
        ranked = [(file_id, 1.0 / (60 + file_id)) for file_id in range(1, count + 1)]
        result = policy.personalize_rankings(connection, ranked, mode)
        assert len(result) == count
        assert set(dict(result)) == set(dict(ranked))

    assert read_tables == {"interaction_history", "favorites"}
    assert len(statements) == 2
    assert statements[0] == statements[1]

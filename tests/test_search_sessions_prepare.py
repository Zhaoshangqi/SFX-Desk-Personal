import struct

import numpy as np
import pytest

from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.search_sessions import ROW_TYPE, SearchSessions


def original_rows(ranked, keyword, semantic):
    rows = np.empty(len(ranked), dtype=ROW_TYPE)
    rows["id"] = [identifier for identifier, score in ranked]
    rows["score"] = [np.nan if score is None else score for identifier, score in ranked]
    rows["keyword"] = [keyword.get(identifier, np.nan) for identifier, score in ranked]
    rows["semantic"] = [semantic.get(identifier, np.nan) for identifier, score in ranked]
    return rows


@pytest.mark.parametrize("count", [0, 1, 8191, 8192, 8193, 32769])
def test_conversion_preserves_exact_numeric_bytes(count):
    rng = np.random.default_rng(71)
    payload_nan = struct.unpack("d", struct.pack("Q", 0x7FF8000000000123))[0]
    special = [None, -0.0, 0.0, payload_nan, float("inf"), -float("inf"), np.float32(.3), 1]
    ranked = [(int(identifier), special[position % len(special)])
              for position, identifier in enumerate(rng.integers(-50000, 50000, size=count))]
    if count:
        ranked[0] = (-(2**63), None)
        ranked[-1] = (2**63 - 1, -0.0)
    keyword = {identifier: special[position % len(special)] for position, (identifier, score) in enumerate(ranked) if position % 3 == 0}
    semantic = {identifier: special[(position + 2) % len(special)] for position, (identifier, score) in enumerate(ranked) if position % 5 == 0}
    sessions = SearchSessions()
    snapshot = sessions.prepare(ranked, keyword, semantic, {})
    assert snapshot.rows.tobytes() == original_rows(ranked, keyword, semantic).tobytes()
    assert snapshot.rows.dtype == ROW_TYPE
    assert not snapshot.rows.flags.writeable
    assert not sessions.snapshots


def test_private_fields_and_metadata_are_preserved_without_aliasing():
    sessions = SearchSessions(max_rows=2)
    metadata = {"retrieval": {"acceptedCount": 2}}
    options = {"filters": {"libraryIds": ["library"]}}
    signatures = b"x" * 64
    snapshot = sessions.prepare([(9, None), (4, -.0)], {}, {}, metadata,
                                executed_options=options, member_signatures=signatures,
                                parent_binding=("parent", "node"), binding="binding", tree_node_id="tree")
    metadata["retrieval"]["acceptedCount"] = 100
    options["filters"]["libraryIds"].clear()
    assert snapshot.metadata == {"retrieval": {"acceptedCount": 2}}
    assert snapshot.executed_options == {"filters": {"libraryIds": ["library"]}}
    assert snapshot.member_signatures == signatures
    assert snapshot.parent_binding == ("parent", "node")
    assert snapshot.binding == "binding"
    assert snapshot.tree_node_id == "tree"
    assert snapshot.expires_at == 0
    assert len(snapshot.token) == 36
    assert sessions.publish(snapshot).rows.tobytes() == snapshot.rows.tobytes()


def test_capacity_rejected_before_dictionary_access():
    class Unreadable(dict):
        def get(self, *args):
            pytest.fail("Over-capacity conversion read a score")

    sessions = SearchSessions(max_rows=1)
    with pytest.raises(ValueError, match="容量"):
        sessions.prepare([(1, .5), (2, .4)], Unreadable(), Unreadable(), {})
    assert not sessions.snapshots


def test_pre_cancelled_prepare_does_not_read_scores():
    context = RequestContext()
    context.cancel()
    sessions = SearchSessions()
    with request_context(context), pytest.raises(RequestCancelled):
        sessions.prepare([(1, .5)], {}, {}, {})
    assert not sessions.snapshots


@pytest.mark.parametrize("count,cancel_at", [(32769, 128), (8193, 8193)])
def test_cancellation_inside_conversion_stops_within_one_batch(count, cancel_at):
    context = RequestContext()
    calls = []

    class Cancelling(dict):
        def get(self, identifier, default):
            calls.append(identifier)
            if len(calls) == cancel_at:
                context.cancel()
            return default

    sessions = SearchSessions()
    with request_context(context), pytest.raises(RequestCancelled):
        sessions.prepare([(identifier, .5) for identifier in range(count)], {}, Cancelling(), {})
    assert len(calls) <= cancel_at + 8192
    assert not sessions.snapshots


def test_capacity_rechecked_before_return_if_changed_during_conversion():
    sessions = SearchSessions(max_rows=2)

    class Resize(dict):
        def get(self, identifier, default):
            sessions.max_rows = 1
            return default

    with pytest.raises(ValueError, match="容量"):
        sessions.prepare([(1, .5), (2, .4)], {}, Resize(), {})
    assert not sessions.snapshots


def test_sized_dict_items_input_preserves_order_and_numeric_bytes():
    ranked = {identifier: None if identifier % 3 == 0 else -.0 for identifier in reversed(range(8193))}.items()
    keyword = {8192: .75, 0: None}
    semantic = {8191: -.5}
    sessions = SearchSessions()
    snapshot = sessions.prepare(ranked, keyword, semantic, {})
    assert snapshot.rows.tobytes() == original_rows(ranked, keyword, semantic).tobytes()
    assert not snapshot.rows.flags.writeable
    assert not sessions.snapshots

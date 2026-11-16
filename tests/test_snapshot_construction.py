import numpy as np

from sfx_model_kit import search_sessions
from sfx_model_kit.search_sessions import ROW_TYPE, SearchSessions


def test_snapshot_columns_are_filled_without_per_row_structured_assignments(monkeypatch):
    original_empty = np.empty

    class ColumnArray(np.ndarray):
        def __setitem__(self, key, value):
            if isinstance(key, (int, np.integer)):
                raise AssertionError("Large snapshots must not assign each structured row in Python")
            return super().__setitem__(key, value)

    def observed_empty(*arguments, **options):
        return original_empty(*arguments, **options).view(ColumnArray)

    monkeypatch.setattr(search_sessions.np, "empty", observed_empty)
    ranked = [(8, None), (1, .5), (6, 1.0 / 63), (19, -0.0)]
    expected = np.asarray([(8, np.nan, np.nan, np.nan), (1, .5, .25, np.nan),
                           (6, 1.0 / 63, np.nan, -0.2), (19, -0.0, np.nan, np.nan)], dtype=ROW_TYPE)
    snapshot = SearchSessions().put(ranked, {1: .25}, {6: -0.2}, {"query": "test"})
    assert snapshot.rows.tobytes() == expected.tobytes()
    assert not snapshot.rows.flags.writeable
    assert snapshot.metadata == {"query": "test"}
    assert SearchSessions().put([], {}, {}, {}).rows.shape == (0,)

from types import SimpleNamespace
import threading

import numpy as np
import pytest

from scripts.ahead_embedding_groups import AheadEmbeddingGroups


def test_ahead_preserves_order_errors_skips_and_single_owner():
    calls = []
    rows = [dict(path=str(index)) for index in range(9)]

    class Group:
        cache = {}
        runtime = SimpleNamespace(scan_group_workers=4)
        def get(self, row):
            calls.append((row['path'], threading.get_ident()))
            if row['path'] == '2':
                raise ValueError('bad file')
            return np.array([[int(row['path'])]], np.float32)

    ahead = AheadEmbeddingGroups(Group(), rows, lambda: None)
    try:
        assert ahead.get(rows[0])[0, 0] == 0
        with pytest.raises(ValueError, match='bad file'):
            ahead.get(rows[2])
        for row in rows[3:]:
            assert ahead.get(row)[0, 0] == int(row['path'])
    finally:
        ahead.cache.clear()
    assert [path for path, ident in calls] == [str(index) for index in range(9)]
    assert len({ident for path, ident in calls}) == 1
    assert calls[0][1] != threading.get_ident()
    assert ahead.closed


def test_cancel_drains_and_close_is_idempotent():
    rows = [dict(path=str(index)) for index in range(8)]
    started = threading.Event()
    finished = threading.Event()
    cancelled = threading.Event()

    class Group:
        cache = {}
        runtime = SimpleNamespace(scan_group_workers=4)
        def get(self, row):
            started.set()
            threading.Event().wait(.07)
            finished.set()
            return np.zeros((1, 512), np.float32)

    def checkpoint():
        if cancelled.is_set():
            raise RuntimeError('cancelled')

    ahead = AheadEmbeddingGroups(Group(), rows, checkpoint)
    assert started.wait(1)
    cancelled.set()
    with pytest.raises(RuntimeError, match='cancelled'):
        ahead.get(rows[0])
    ahead.close()
    ahead.close()
    assert finished.is_set()


def test_ahead_is_bounded_to_one_future_plus_current_batch():
    calls = []
    rows = [dict(path=str(index)) for index in range(100)]
    second = threading.Event()

    class Group:
        cache = {}
        runtime = SimpleNamespace(scan_group_workers=4)
        def get(self, row):
            calls.append(row['path'])
            if row['path'] == '7':
                second.set()
            return row['path']

    ahead = AheadEmbeddingGroups(Group(), rows, lambda: None)
    try:
        assert ahead.get(rows[0]) == '0'
        assert second.wait(1)
        assert len(calls) == 8
        assert len(ahead.ready) == 3
    finally:
        ahead.close()


def test_fatal_error_is_not_reclassified_as_bad_file():
    rows = [dict(path='first'), dict(path='second')]

    class Group:
        cache = {}
        runtime = SimpleNamespace(scan_group_workers=4)
        def get(self, row):
            raise MemoryError('allocation failed')

    ahead = AheadEmbeddingGroups(Group(), rows, lambda: None)
    try:
        with pytest.raises(MemoryError, match='allocation failed'):
            ahead.get(rows[0])
    finally:
        ahead.close()
